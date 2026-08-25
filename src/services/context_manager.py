"""
会话上下文管理器
负责会话管理、上下文构建、上下文压缩等核心功能
"""

import os
import sys
import logging
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.utils.database import ChatDatabase
from src.config import Config
from src.utils.model_config import ModelRole, get_model
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS

load_dotenv()

logger = logging.getLogger(__name__)


@dataclass
class SessionContext:
    """会话上下文数据结构"""
    session_id: str
    title: str
    messages: List[Dict] = field(default_factory=list)
    uploaded_file: Optional[str] = None
    intent_history: List[str] = field(default_factory=list)
    context_summary: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    user_id: Optional[str] = None


class ContextManager:
    """
    会话上下文管理器
    
    核心职责：
    1. 会话生命周期管理（创建、切换、删除、重命名）
    2. 上下文构建（为 LLM 准备多轮对话历史）
    3. 上下文压缩（智能摘要长对话）
    4. 文件关联管理
    """
    
    MAX_CONTEXT_MESSAGES = 20
    MAX_SUMMARY_LENGTH = 2000
    COMPRESS_THRESHOLD = int(os.getenv("CONTEXT_AUTO_COMPRESS_THRESHOLD", "24"))
    SUMMARY_REFRESH_INTERVAL = int(os.getenv("CONTEXT_SUMMARY_REFRESH_INTERVAL", "8"))
    RECENT_MESSAGES_WITH_SUMMARY = int(os.getenv("CONTEXT_RECENT_MESSAGES_WITH_SUMMARY", "8"))
    COMPRESS_SOURCE_WINDOW = int(os.getenv("CONTEXT_COMPRESS_SOURCE_WINDOW", "50"))
    SUMMARY_META_KEY = "_context_summary_meta"
    
    def __init__(
        self,
        db_path: str = "./data/opsmind.db",
        *,
        initialize_default_session: bool = True,
        database: Optional[ChatDatabase] = None,
    ):
        """
        初始化上下文管理器
        
        Args:
            db_path: 数据库路径
        """
        self.db = database or ChatDatabase(db_path)
        self._current_session_id: Optional[str] = None
        self._session_cache: Dict[str, SessionContext] = {}
        
        if initialize_default_session:
            self._init_default_session()
        logger.info("ContextManager 初始化完成")

    def _resolve_context_settings(
        self,
        *,
        session_id: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved_user_id = user_id
        if resolved_user_id is None and session_id is not None:
            session = self.db.get_session(session_id)
            if session is not None:
                resolved_user_id = session.get("user_id")

        app_settings = self.db.get_app_settings()
        settings = {
            "context_auto_compress_enabled": bool(
                app_settings.get("context_auto_compress_enabled", True)
            ),
            "context_auto_compress_threshold": int(
                app_settings.get("context_auto_compress_threshold", self.COMPRESS_THRESHOLD)
            ),
            "context_summary_refresh_interval": int(
                app_settings.get("context_summary_refresh_interval", self.SUMMARY_REFRESH_INTERVAL)
            ),
            "recent_messages_with_summary": int(
                app_settings.get("recent_messages_with_summary", self.RECENT_MESSAGES_WITH_SUMMARY)
            ),
        }

        if resolved_user_id:
            user_preferences = self.db.get_user_preferences(str(resolved_user_id))
            for key in (
                "context_auto_compress_enabled",
                "context_auto_compress_threshold",
                "context_summary_refresh_interval",
                "recent_messages_with_summary",
            ):
                if key in user_preferences and user_preferences[key] is not None:
                    settings[key] = user_preferences[key]

        settings["context_auto_compress_enabled"] = bool(settings["context_auto_compress_enabled"])
        settings["context_auto_compress_threshold"] = max(8, int(settings["context_auto_compress_threshold"]))
        settings["context_summary_refresh_interval"] = max(1, int(settings["context_summary_refresh_interval"]))
        settings["recent_messages_with_summary"] = max(1, int(settings["recent_messages_with_summary"]))
        return settings
    
    def _init_default_session(self, user_id: Optional[str] = None):
        """初始化默认会话"""
        sessions = self.db.list_sessions(limit=1, user_id=user_id)
        if sessions:
            self._current_session_id = sessions[0]["session_id"]
        else:
            self._current_session_id = self.db.create_session("默认会话", user_id=user_id)
        logger.info(f"当前会话: {self._current_session_id}")
    
    @property
    def current_session_id(self) -> str:
        """获取当前会话ID"""
        if self._current_session_id is None:
            self._init_default_session()
        return self._current_session_id
    
    def create_session(self, title: str = None, user_id: Optional[str] = None) -> str:
        """
        创建新会话
        
        Args:
            title: 会话标题，默认自动生成
            
        Returns:
            新会话的ID
        """
        session_id = self.db.create_session(title, user_id=user_id)
        self._current_session_id = session_id
        self._session_cache.pop(session_id, None)
        logger.info(f"创建会话: {session_id}")
        return session_id
    
    def switch_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        """
        切换到指定会话
        
        Args:
            session_id: 目标会话ID
            
        Returns:
            是否切换成功
        """
        session = self.db.get_session(session_id, user_id=user_id)
        if session is None:
            logger.warning(f"会话不存在: {session_id}")
            return False
        
        self._current_session_id = session_id
        self._session_cache.pop(session_id, None)
        logger.info(f"切换到会话: {session_id}")
        return True
    
    def get_current_session(self) -> SessionContext:
        """
        获取当前会话的完整上下文
        
        Returns:
            SessionContext 对象
        """
        return self.get_session_context(self.current_session_id)
    
    def get_session_context(self, session_id: str, user_id: Optional[str] = None) -> SessionContext:
        """
        获取指定会话的完整上下文
        
        Args:
            session_id: 会话ID
            
        Returns:
            SessionContext 对象
        """
        session_info = None
        if user_id is not None:
            session_info = self.db.get_session(session_id, user_id=user_id)
            if session_info is None:
                raise ValueError(f"会话不存在: {session_id}")

        cached = self._session_cache.get(session_id)
        if cached is not None and (
            session_info is None or cached.user_id == session_info.get("user_id")
        ):
            return cached

        if session_info is None:
            session_info = self.db.get_session(session_id)
        if session_info is None:
            raise ValueError(f"会话不存在: {session_id}")
        
        messages = self.db.get_messages(session_id)
        
        intent_history = [
            msg.get("intent") for msg in messages 
            if msg.get("intent") and msg.get("role") == "assistant"
        ]
        
        context = SessionContext(
            session_id=session_id,
            title=session_info.get("title", "未命名会话"),
            messages=messages,
            uploaded_file=session_info.get("file_path"),
            intent_history=intent_history,
            context_summary=session_info.get("context_summary"),
            metadata=session_info.get("metadata", {}),
            created_at=session_info.get("created_at"),
            updated_at=session_info.get("updated_at"),
            user_id=session_info.get("user_id"),
        )
        
        self._session_cache[session_id] = context
        return context
    
    def list_sessions(self, limit: int = 50, user_id: Optional[str] = None) -> List[Dict]:
        """
        获取会话列表
        
        Args:
            limit: 返回数量限制
            
        Returns:
            会话列表
        """
        return self.db.list_sessions(limit, user_id=user_id)
    
    def delete_session(self, session_id: str, user_id: Optional[str] = None) -> bool:
        """
        删除会话
        
        Args:
            session_id: 会话ID
            
        Returns:
            是否删除成功
        """
        if session_id == self._current_session_id:
            sessions = self.db.list_sessions(user_id=user_id)
            if len(sessions) <= 1:
                self.db.create_session("新会话", user_id=user_id)
        
        result = self.db.delete_session(session_id, user_id=user_id)
        self._session_cache.pop(session_id, None)
        
        if session_id == self._current_session_id:
            sessions = self.db.list_sessions(limit=1, user_id=user_id)
            if sessions:
                self._current_session_id = sessions[0]["session_id"]
        
        logger.info(f"删除会话: {session_id}")
        return result
    
    def rename_session(self, session_id: str, title: str, user_id: Optional[str] = None) -> bool:
        """
        重命名会话
        
        Args:
            session_id: 会话ID
            title: 新标题
            
        Returns:
            是否成功
        """
        result = self.db.update_session(session_id, user_id=user_id, title=title)
        self._session_cache.pop(session_id, None)
        return result
    
    def add_message(self, role: str, content: str, intent: str = None,
                    session_id: str = None, metadata: Dict = None, 
                    timestamp: str = None) -> int:
        """
        添加消息到会话
        
        Args:
            role: 角色（user/assistant/info/error）
            content: 消息内容
            intent: 意图类型
            session_id: 会话ID，默认当前会话
            metadata: 额外元数据
            timestamp: 时间戳，默认自动生成
            
        Returns:
            消息ID
        """
        if session_id is None:
            session_id = self.current_session_id
        
        if timestamp is None:
            timestamp = datetime.now().strftime("%H:%M")
        
        message_id = self.db.add_message(
            role=role,
            content=content,
            timestamp=timestamp,
            intent=intent,
            session_id=session_id,
            metadata=metadata
        )
        
        self._session_cache.pop(session_id, None)
        
        return message_id
    
    def get_messages(self, session_id: str = None) -> List[Dict]:
        """
        获取会话消息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            消息列表
        """
        if session_id is None:
            session_id = self.current_session_id
        return self.db.get_messages(session_id)
    
    def clear_session(self, session_id: str = None, user_id: Optional[str] = None) -> bool:
        """
        清空会话消息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            是否成功
        """
        if session_id is None:
            session_id = self.current_session_id

        if self.db.get_session(session_id, user_id=user_id) is None:
            logger.warning(f"会话不存在，无法清空消息: {session_id}")
            return False
        
        result = self.db.clear_session_messages(session_id, user_id=user_id)
        if result:
            session = self.db.get_session(session_id, user_id=user_id)
            if session is not None:
                metadata = dict(session.get("metadata") or {})
                if self.SUMMARY_META_KEY in metadata:
                    metadata.pop(self.SUMMARY_META_KEY, None)
                    self.db.update_session(session_id, user_id=user_id, metadata=metadata)
        self._session_cache.pop(session_id, None)
        return result
    
    def set_session_file(self, session_id: str, file_path: str, user_id: Optional[str] = None) -> bool:
        """
        关联文件到会话
        
        Args:
            session_id: 会话ID
            file_path: 文件路径
            
        Returns:
            是否成功
        """
        result = self.db.update_session(session_id, user_id=user_id, file_path=file_path)
        self._session_cache.pop(session_id, None)
        logger.info(f"会话 {session_id} 关联文件: {file_path}")
        return result
    
    def get_session_file(self, session_id: str = None, user_id: Optional[str] = None) -> Optional[str]:
        """
        获取会话关联的文件
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            文件路径，未关联返回None
        """
        if session_id is None:
            session_id = self.current_session_id
        
        session = self.db.get_session(session_id, user_id=user_id)
        if session:
            return session.get("file_path")
        return None
    
    def build_context_summary_message(
        self,
        session_id: str = None,
        user_id: Optional[str] = None,
    ) -> Optional[Dict[str, str]]:
        if session_id is None:
            session_id = self.current_session_id

        context = self.get_session_context(session_id, user_id=user_id)
        settings = self._resolve_context_settings(session_id=session_id, user_id=user_id)
        if not settings["context_auto_compress_enabled"]:
            return None
        if not context.context_summary:
            return None

        return {
            "role": "system",
            "content": f"之前的对话摘要：{context.context_summary}",
        }

    def build_context_for_llm(self, session_id: str = None,
                               max_messages: int = None,
                               user_id: Optional[str] = None) -> List[Dict]:
        """
        构建 LLM 上下文消息
        
        将历史对话转换为 LLM 可接受的格式
        
        Args:
            session_id: 会话ID，默认当前会话
            max_messages: 最大消息数，默认使用 MAX_CONTEXT_MESSAGES
            
        Returns:
            LLM 消息格式列表 [{"role": "user/assistant", "content": "..."}]
        """
        if session_id is None:
            session_id = self.current_session_id
        if max_messages is None:
            max_messages = self.MAX_CONTEXT_MESSAGES
        
        context = self.get_session_context(session_id, user_id=user_id)
        settings = self._resolve_context_settings(session_id=session_id, user_id=user_id)
        
        llm_messages = []
        
        summary_message = self.build_context_summary_message(session_id, user_id=user_id)
        if summary_message:
            llm_messages.append(summary_message)

        recent_limit = max_messages
        if context.context_summary and settings["context_auto_compress_enabled"]:
            recent_limit = min(max_messages, int(settings["recent_messages_with_summary"]))
        
        recent_messages = self.db.get_recent_messages(
            session_id, 
            limit=recent_limit
        )
        
        for msg in recent_messages:
            llm_messages.append({
                "role": msg["role"],
                "content": msg["content"]
            })
        
        logger.debug(f"构建上下文: {len(llm_messages)} 条消息")
        return llm_messages
    
    def build_enhanced_query(self, query: str, session_id: str = None) -> str:
        """
        构建增强查询（包含上下文信息）
        
        用于意图识别等场景，将上下文信息融入查询
        
        Args:
            query: 原始查询
            session_id: 会话ID
            
        Returns:
            增强后的查询
        """
        if session_id is None:
            session_id = self.current_session_id

        context = self.get_session_context(session_id)
        settings = self._resolve_context_settings(session_id=session_id)
        
        context_hints = []
        
        if context.uploaded_file:
            context_hints.append(f"已上传数据文件")

        if settings["context_auto_compress_enabled"] and context.context_summary:
            summary_preview = context.context_summary[:120].strip()
            if len(context.context_summary) > 120:
                summary_preview += "..."
            context_hints.append(f"之前对话摘要: {summary_preview}")
        
        if context_hints:
            enhanced = f"[上下文: {'; '.join(context_hints)}] {query}"
            return enhanced
        
        return query
    
    def should_auto_compress(self, session_id: str = None, user_id: Optional[str] = None) -> bool:
        if session_id is None:
            session_id = self.current_session_id

        session = self.db.get_session(session_id, user_id=user_id)
        if session is None:
            return False

        total_messages = self.db.get_message_count(session_id)
        settings = self._resolve_context_settings(session_id=session_id, user_id=user_id)
        if not settings["context_auto_compress_enabled"]:
            return False

        if total_messages < int(settings["context_auto_compress_threshold"]):
            return False

        summary_meta = dict(((session.get("metadata") or {}).get(self.SUMMARY_META_KEY)) or {})
        if not session.get("context_summary"):
            return True

        try:
            summarized_count = int(summary_meta.get("message_count") or 0)
        except (TypeError, ValueError):
            summarized_count = 0

        return total_messages - summarized_count >= int(settings["context_summary_refresh_interval"])

    def maybe_auto_compress_context(
        self,
        session_id: str = None,
        user_id: Optional[str] = None,
        force: bool = False,
    ) -> Optional[str]:
        if force or self.should_auto_compress(session_id, user_id=user_id):
            return self.compress_context(session_id, user_id=user_id, force=force)
        return None

    def compress_context(self, session_id: str = None, user_id: Optional[str] = None, force: bool = False) -> str:
        """
        压缩会话上下文
        
        将长对话压缩为摘要，减少 token 使用
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            生成的摘要
        """
        if session_id is None:
            session_id = self.current_session_id
        
        session = self.db.get_session(session_id, user_id=user_id)
        if session is None:
            logger.warning(f"会话不存在，无法压缩上下文: {session_id}")
            return None

        total_messages = self.db.get_message_count(session_id)
        messages = self.db.get_recent_messages(session_id, limit=self.COMPRESS_SOURCE_WINDOW)

        settings = self._resolve_context_settings(session_id=session_id, user_id=user_id)
        if not settings["context_auto_compress_enabled"]:
            return None

        if not force and total_messages < int(settings["context_auto_compress_threshold"]):
            logger.debug("消息数量不足，无需压缩")
            return None

        if not messages:
            return None

        conversation_parts: List[str] = []
        existing_summary = session.get("context_summary")
        if existing_summary:
            conversation_parts.append(f"已有对话摘要：\n{existing_summary}")

        conversation_parts.append(
            "最近消息：\n" + "\n".join([
                f"{msg['role']}: {msg['content']}"
                for msg in messages
            ])
        )
        conversation_text = "\n\n".join(conversation_parts)
        
        summary = self._generate_summary(conversation_text)
        
        if summary:
            metadata = dict(session.get("metadata") or {})
            metadata[self.SUMMARY_META_KEY] = {
                "message_count": total_messages,
                "updated_at": datetime.now().isoformat(),
                "recent_window": len(messages),
            }
            self.db.update_session(
                session_id,
                user_id=user_id,
                context_summary=summary,
                metadata=metadata,
            )
            self._session_cache.pop(session_id, None)
            logger.info(f"会话 {session_id} 上下文已压缩")
        
        return summary
    
    def _generate_summary(self, conversation_text: str) -> Optional[str]:
        """
        使用 LLM 生成对话摘要
        
        Args:
            conversation_text: 对话文本
            
        Returns:
            摘要文本
        """
        try:
            from openai import OpenAI
            
            api_key = Config.DEEPSEEK_API_KEY
            api_base = Config.DEEPSEEK_API_BASE
            
            if not api_key:
                logger.warning("未配置 DEEPSEEK_API_KEY，跳过摘要生成")
                return None
            
            client = OpenAI(
                api_key=api_key,
                base_url=api_base
            )
            
            response = client.chat.completions.create(
                model=get_model(ModelRole.SYNTHESIS),
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个对话摘要助手。请将以下对话内容压缩为简洁的摘要，保留关键信息和上下文。摘要长度不超过500字。"
                    },
                    {
                        "role": "user",
                        "content": f"请总结以下对话：\n\n{conversation_text}"
                    }
                ],
                max_tokens=500,
                timeout=LLM_TIMEOUT_SECONDS,
                temperature=0.3
            )
            
            summary = response.choices[0].message.content
            return summary
            
        except Exception as e:
            logger.error(f"生成摘要失败: {str(e)}")
            return None
    
    def get_session_stats(self, session_id: str = None) -> Dict:
        """
        获取会话统计信息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            统计信息字典
        """
        if session_id is None:
            session_id = self.current_session_id
        
        context = self.get_session_context(session_id)
        
        message_count = len(context.messages)
        user_count = sum(1 for m in context.messages if m.get("role") == "user")
        assistant_count = sum(1 for m in context.messages if m.get("role") == "assistant")
        
        rag_count = context.intent_history.count("RAG")
        data_count = context.intent_history.count("DATA")
        
        return {
            "session_id": session_id,
            "title": context.title,
            "message_count": message_count,
            "user_message_count": user_count,
            "assistant_message_count": assistant_count,
            "rag_query_count": rag_count,
            "data_query_count": data_count,
            "has_file": context.uploaded_file is not None,
            "has_summary": context.context_summary is not None,
            "created_at": context.created_at,
            "updated_at": context.updated_at
        }
    
    def auto_title_from_first_message(self, session_id: str = None) -> bool:
        """
        根据第一条用户消息自动设置会话标题
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            是否成功
        """
        if session_id is None:
            session_id = self.current_session_id
        
        messages = self.db.get_messages(session_id, limit=5)
        
        for msg in messages:
            if msg.get("role") == "user":
                content = msg.get("content", "")
                title = content[:30]
                if len(content) > 30:
                    title += "..."
                return self.rename_session(session_id, title)
        
        return False


_context_manager_instance: Optional[ContextManager] = None


def get_context_manager() -> ContextManager:
    """获取全局 ContextManager 实例"""
    global _context_manager_instance
    if _context_manager_instance is None:
        _context_manager_instance = ContextManager()
    return _context_manager_instance


def init_context_manager(db_path: str = "./data/opsmind.db") -> ContextManager:
    """初始化全局 ContextManager 实例"""
    global _context_manager_instance
    _context_manager_instance = ContextManager(db_path)
    return _context_manager_instance


if __name__ == "__main__":
    print("=" * 70)
    print("ContextManager 测试")
    print("=" * 70)
    
    cm = ContextManager()
    
    print(f"\n当前会话ID: {cm.current_session_id}")
    
    session_id = cm.create_session("测试会话")
    print(f"创建会话: {session_id}")
    
    cm.switch_session(session_id)
    print(f"切换到会话: {session_id}")
    
    cm.add_message("user", "你好，我想了解公司的请假流程")
    cm.add_message("assistant", "好的，我来帮您查询请假流程相关信息", intent="RAG")
    cm.add_message("user", "帮我分析一下销售数据")
    cm.add_message("assistant", "请先上传销售数据文件", intent="DATA")
    
    messages = cm.get_messages()
    print(f"\n消息数量: {len(messages)}")
    for msg in messages:
        print(f"  [{msg['role']}] {msg['content'][:50]}...")
    
    context = cm.get_current_session()
    print(f"\n意图历史: {context.intent_history}")
    
    llm_context = cm.build_context_for_llm()
    print(f"\nLLM 上下文消息数: {len(llm_context)}")
    
    stats = cm.get_session_stats()
    print(f"\n会话统计:")
    print(f"  消息数: {stats['message_count']}")
    print(f"  RAG 查询: {stats['rag_query_count']}")
    print(f"  DATA 查询: {stats['data_query_count']}")
    
    cm.rename_session(session_id, "请假流程咨询")
    print(f"\n重命名会话成功")
    
    sessions = cm.list_sessions()
    print(f"\n会话列表 ({len(sessions)} 个):")
    for s in sessions:
        print(f"  - {s['session_id']}: {s['title']}")
    
    print("\n" + "=" * 70)
    print("测试完成")
    print("=" * 70)
