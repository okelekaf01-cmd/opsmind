"""
OpsMind 中枢大脑 - 工作流集成
将 router（意图识别）、knowledge_engine（知识库）、data_engine（数据分析）
整合为一个完整的工作流程
集成会话上下文管理功能
"""

import os
import sys
import logging
from typing import Dict, Optional, Any, Tuple, List
from enum import Enum
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.router import get_intent, route_query, classify_query, IntentResult, Domain, LogicPattern
from src.services import MaxKBEngine, DataAnalysisEngine
from src.services.context_manager import ContextManager, SessionContext, get_context_manager
from src.agent import OpsMindAgent

load_dotenv()

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)


class IntentType(str, Enum):
    """意图类型枚举（一级路由）"""
    RAG  = "RAG"
    DATA = "DATA"


class WorkflowState(str, Enum):
    """工作流状态枚举"""
    IDLE = "idle"
    PROCESSING = "processing"
    WAITING_FILE = "waiting_file"
    SUCCESS = "success"
    ERROR = "error"


class OpsMindCore:
    """
    OpsMind 中枢大脑
    
    核心职责：
    1. 接收用户输入
    2. 识别用户意图
    3. 路由到相应的处理引擎
    4. 管理会话状态和上下文
    5. 返回最终结果
    """
    
    def __init__(self,
                 charts_path: str = "./data/exports/charts",
                 timeout: int = 30,
                 db_path: str = "./data/opsmind.db"):
        """
        初始化 OpsMind 中枢大脑
        
        Args:
            charts_path: 图表保存路径
            timeout: 请求超时时间（秒）
            db_path: 数据库路径
        """
        self.charts_path = charts_path
        self.timeout = timeout
        
        self.kb_engine = MaxKBEngine(timeout=timeout)
        self.data_engine = DataAnalysisEngine(
            save_charts=True,
            charts_path=charts_path
        )

        self.context_manager = ContextManager(db_path=db_path)

        self.agent = OpsMindAgent(
            knowledge_engine=self.kb_engine,
            data_engine=self.data_engine,
            charts_path=charts_path
        )

        self.current_state = WorkflowState.IDLE
        self.current_intent: Optional[IntentType] = None
        self._last_intent_result: Optional[IntentResult] = None  # 最近一次三维分类结果（保留备用）

        logger.info("OpsMind 中枢大脑初始化完成（已集成上下文管理 + ReAct Agent）")
    
    @property
    def current_session_id(self) -> str:
        """获取当前会话ID"""
        return self.context_manager.current_session_id
    
    def create_session(self, title: str = None) -> str:
        """
        创建新会话
        
        Args:
            title: 会话标题
            
        Returns:
            新会话ID
        """
        session_id = self.context_manager.create_session(title)
        self.current_state = WorkflowState.IDLE
        self.current_intent = None
        return session_id
    
    def switch_session(self, session_id: str) -> bool:
        """
        切换会话
        
        Args:
            session_id: 目标会话ID
            
        Returns:
            是否切换成功
        """
        result = self.context_manager.switch_session(session_id)
        if result:
            self.current_state = WorkflowState.IDLE
            self.current_intent = None
            
            file_path = self.context_manager.get_session_file(session_id)
            if file_path and os.path.exists(file_path):
                self.data_engine.charts_path = self.charts_path
        return result
    
    def delete_session(self, session_id: str) -> bool:
        """
        删除会话
        
        Args:
            session_id: 会话ID
            
        Returns:
            是否删除成功
        """
        return self.context_manager.delete_session(session_id)
    
    def list_sessions(self) -> List[Dict]:
        """
        获取会话列表
        
        Returns:
            会话列表
        """
        return self.context_manager.list_sessions()
    
    def get_current_session(self) -> SessionContext:
        """
        获取当前会话上下文
        
        Returns:
            SessionContext 对象
        """
        return self.context_manager.get_current_session()
    
    def set_uploaded_file(self, file_path: str, session_id: str = None) -> None:
        """
        设置上传的文件
        
        Args:
            file_path: 文件路径
            session_id: 会话ID，默认当前会话
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")
        
        if session_id is None:
            session_id = self.current_session_id
        
        self.context_manager.set_session_file(session_id, file_path)
        logger.info(f"上传文件: {file_path} -> 会话: {session_id}")
    
    def get_uploaded_file(self, session_id: str = None) -> Optional[str]:
        """
        获取当前会话关联的文件
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            文件路径
        """
        return self.context_manager.get_session_file(session_id)
    
    def set_charts_path(self, charts_path: str) -> None:
        """
        设置图表保存路径
        
        Args:
            charts_path: 图表保存路径
        """
        Path(charts_path).mkdir(parents=True, exist_ok=True)
        self.charts_path = charts_path
        self.data_engine.charts_path = charts_path
        logger.info(f"图表保存路径已设置: {charts_path}")
    
    def clear_uploaded_file(self, session_id: str = None) -> None:
        """
        清除上传的文件
        
        Args:
            session_id: 会话ID，默认当前会话
        """
        if session_id is None:
            session_id = self.current_session_id
        self.context_manager.set_session_file(session_id, None)
        logger.info(f"已清除会话 {session_id} 的文件")
    
    def recognize_intent(self, query: str, use_context: bool = True) -> Tuple[IntentType, Dict[str, Any]]:
        """
        识别用户意图（三维分类：primary + domain + logic）

        Args:
            query: 用户查询
            use_context: 是否使用上下文增强查询

        Returns:
            (IntentType, route_info_dict)
            route_info 中包含 primary/domain/logic/domain_context/logic_context
        """
        try:
            logger.info(f"识别意图: {query}")

            if use_context:
                enhanced_query = self.context_manager.build_enhanced_query(query)
                logger.debug(f"增强查询: {enhanced_query}")
            else:
                enhanced_query = query

            # 单次 LLM 调用，同时获得 primary + domain + logic
            intent_result: IntentResult = classify_query(enhanced_query)
            self._last_intent_result = intent_result   # 缓存供 _handle_data_query 使用

            intent = IntentType(intent_result.primary)
            self.current_intent = intent

            route_info = {
                **intent_result.to_dict(),
                "query":          enhanced_query,
                "handler":        "RAG Handler" if intent == IntentType.RAG else "DATA Handler",
                "domain_context": intent_result.domain_context,
                "logic_context":  intent_result.logic_context,
            }

            logger.info(
                f"识别结果: primary={intent.value}, "
                f"domain={intent_result.domain}, logic={intent_result.logic}"
            )
            return intent, route_info

        except Exception as e:
            logger.error(f"意图识别失败: {str(e)}")
            raise
    
    def _handle_rag_query(self, query: str, session_id: str = None) -> Dict[str, Any]:
        """
        处理 RAG（知识库查询）类问题
        
        Args:
            query: 用户查询
            session_id: 会话ID
            
        Returns:
            处理结果
        """
        if session_id is None:
            session_id = self.current_session_id
        
        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 RAG 查询: {query}")
            
            result = self.kb_engine.ask_knowledge_base(query)
            
            self.current_state = WorkflowState.SUCCESS
            
            return {
                "status": "success",
                "intent": IntentType.RAG.value,
                "query": query,
                "type": "知识库查询",
                "answer": result.get("answer"),
                "sources": result.get("sources", []),
                "confidence": result.get("confidence", 0),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
        
        except Exception as e:
            logger.error(f"RAG 查询处理失败: {str(e)}")
            self.current_state = WorkflowState.ERROR
            
            return {
                "status": "error",
                "intent": IntentType.RAG.value,
                "query": query,
                "type": "知识库查询",
                "error": str(e),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
    
    def _handle_data_query(self, query: str, session_id: str = None) -> Dict[str, Any]:
        """
        处理 DATA（数据分析）类问题
        
        Args:
            query: 用户查询
            session_id: 会话ID
            
        Returns:
            处理结果或等待状态
        """
        if session_id is None:
            session_id = self.current_session_id
        
        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 DATA 查询: {query}")
            
            uploaded_file = self.context_manager.get_session_file(session_id)
            
            if not uploaded_file:
                logger.warning("未上传文件，等待用户上传")
                self.current_state = WorkflowState.WAITING_FILE
                
                return {
                    "status": "waiting",
                    "intent": IntentType.DATA.value,
                    "query": query,
                    "type": "数据分析",
                    "message": "请上传 Excel 或 CSV 文件，我会帮你分析数据",
                    "accepted_formats": [".xlsx", ".xls", ".csv"],
                    "timestamp": datetime.now().isoformat(),
                    "session_id": session_id
                }
            
            if not os.path.exists(uploaded_file):
                logger.error("上传的文件已被删除或移动")
                self.context_manager.set_session_file(session_id, None)
                self.current_state = WorkflowState.WAITING_FILE
                
                return {
                    "status": "waiting",
                    "intent": IntentType.DATA.value,
                    "query": query,
                    "type": "数据分析",
                    "message": "上传的文件已被删除，请重新上传文件",
                    "timestamp": datetime.now().isoformat(),
                    "session_id": session_id
                }
            
            # 从最近的意图分类结果中提取 domain/logic（若有）
            ir = self._last_intent_result
            domain = ir.domain if ir else None
            logic  = ir.logic  if ir else None

            logger.info(f"分析文件: {uploaded_file} (domain={domain}, logic={logic})")
            result = self.data_engine.analyze(uploaded_file, query, domain=domain, logic=logic)
            
            self.current_state = WorkflowState.SUCCESS
            
            result["intent"]  = IntentType.DATA.value
            result["type"]    = "数据分析"
            result["file"]    = uploaded_file
            result["timestamp"] = datetime.now().isoformat()
            result["session_id"] = session_id
            result["domain"]  = domain
            result["logic"]   = logic
            
            return result
        
        except Exception as e:
            logger.error(f"DATA 查询处理失败: {str(e)}")
            self.current_state = WorkflowState.ERROR
            
            return {
                "status": "error",
                "intent": IntentType.DATA.value,
                "query": query,
                "type": "数据分析",
                "file": self.context_manager.get_session_file(session_id),
                "error": str(e),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
    
    def process_query(self, query: str, session_id: str = None) -> Dict[str, Any]:
        """
        处理用户查询的主流程（委托给 ReAct Agent）

        完整流程：
        1. 保存用户消息到会话
        2. 获取上传文件和会话历史
        3. 委托 OpsMindAgent.run() 执行 ReAct 循环
        4. 保存助手回复到会话
        5. 返回结果

        Args:
            query: 用户查询文本
            session_id: 会话ID，默认当前会话

        Returns:
            处理结果字典
        """
        if session_id is None:
            session_id = self.current_session_id

        try:
            logger.info(f"开始处理查询: {query} (会话: {session_id})")
            self.current_state = WorkflowState.PROCESSING

            # 保存用户消息
            self.context_manager.add_message(
                role="user",
                content=query,
                session_id=session_id
            )

            # 获取会话关联的文件
            file_path = self.context_manager.get_session_file(session_id)

            # 若有文件但文件已不存在，清除并提示
            if file_path and not os.path.exists(file_path):
                logger.warning(f"文件已丢失: {file_path}，清除会话文件记录")
                self.context_manager.set_session_file(session_id, None)
                file_path = None

            # 获取增强上下文（含摘要）供 Agent 使用
            raw_ctx = self.context_manager.build_context_for_llm(session_id, max_messages=10)
            context_summary = next((m["content"] for m in raw_ctx if m["role"] == "system"), None)
            history = [m for m in raw_ctx if m["role"] != "system"]
            history = [m for m in history if not (m.get("role") == "user" and m.get("content") == query)]

            # P5: 扫描上一条含图表/表格的助手消息
            prev_analysis_hint = ""
            try:
                all_msgs = self.context_manager.get_messages(session_id)
                for msg in reversed(all_msgs):
                    if msg.get("role") == "assistant" and msg.get("metadata"):
                        meta = msg["metadata"]
                        charts = meta.get("charts", [])
                        tables = meta.get("tables", [])
                        if charts or tables:
                            parts = []
                            if charts:
                                parts.append(f"已生成图表: {', '.join(os.path.basename(c) for c in charts[:5])}")
                            if tables:
                                parts.append(f"已生成表格: {len(tables)} 个")
                            prev_analysis_hint = "; ".join(parts)
                            break
            except Exception:
                pass

            # 路由器预判：单次 LLM 调用获取 domain/logic，注入 Agent 上下文
            # 置信度低于阈值时丢弃 domain/logic，避免错误意图误导分析
            CONFIDENCE_THRESHOLD = 0.6
            try:
                enhanced_query = self.context_manager.build_enhanced_query(query, session_id)
                intent_result = classify_query(enhanced_query)
                self._last_intent_result = intent_result
                if intent_result.confidence >= CONFIDENCE_THRESHOLD:
                    pre_domain = intent_result.domain
                    pre_logic  = intent_result.logic
                    logger.info(
                        f"[Router] domain={pre_domain}, logic={pre_logic}, "
                        f"confidence={intent_result.confidence:.2f} ✓"
                    )
                else:
                    pre_domain = pre_logic = None
                    logger.info(
                        f"[Router] 置信度 {intent_result.confidence:.2f} < {CONFIDENCE_THRESHOLD}，"
                        f"丢弃 domain/logic 预判"
                    )
            except Exception as e:
                logger.warning(f"[Router] classify_query 失败，跳过预判: {e}")
                pre_domain = pre_logic = None

            # 委托 Agent 执行 ReAct 循环
            result = self.agent.run(
                query=query,
                file_path=file_path,
                session_messages=history,
                domain=pre_domain,
                logic=pre_logic,
                context_summary=context_summary,
                prev_analysis_hint=prev_analysis_hint,
            )

            # 补充会话/时间信息
            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())

            # 更新当前意图状态（兼容 get_status()）
            intent_str = result.get("intent", "RAG")
            try:
                self.current_intent = IntentType(intent_str if intent_str in ("RAG", "DATA") else "RAG")
            except ValueError:
                self.current_intent = IntentType.RAG
            self.current_state = WorkflowState.SUCCESS

            # 保存助手回复到会话
            if result.get("status") == "success":
                answer_content = result.get("response") or result.get("answer", "")
                self.context_manager.add_message(
                    role="assistant",
                    content=answer_content,
                    intent=intent_str,
                    session_id=session_id,
                    metadata={
                        "sources": result.get("sources", []),
                        "charts": result.get("chart_files", []),
                        "tables": result.get("tables", []),
                        "tool_calls": result.get("tool_calls_log", [])
                    }
                )
                self.context_manager.auto_title_from_first_message(session_id)

            # P4: 自动触发后台上下文压缩（不阻塞当前响应）
            try:
                msg_count = self.context_manager.db.get_message_count(session_id)
                if msg_count >= self.context_manager.COMPRESS_THRESHOLD:
                    ctx = self.context_manager.get_session_context(session_id)
                    if ctx.context_summary is None:
                        import threading
                        threading.Thread(
                            target=self.context_manager.compress_context,
                            args=(session_id,), daemon=True
                        ).start()
                        logger.info(f"[Context] 后台压缩已触发 (消息数={msg_count})")
            except Exception as e:
                logger.warning(f"[Context] 自动压缩检查失败: {e}")

            logger.info(f"查询处理完成，intent={intent_str}, 状态: {self.current_state.value}")
            return result

        except Exception as e:
            logger.error(f"查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR

            return {
                "status": "error",
                "query": query,
                "error": f"处理失败: {str(e)}",
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            }
    
    def get_status(self) -> Dict[str, Any]:
        """
        获取当前工作流状态
        
        Returns:
            状态信息
        """
        session = self.context_manager.get_current_session()
        
        return {
            "state": self.current_state.value,
            "intent": self.current_intent.value if self.current_intent else None,
            "has_file": session.uploaded_file is not None,
            "file_path": session.uploaded_file,
            "session_id": self.current_session_id,
            "session_title": session.title,
            "message_count": len(session.messages),
            "timestamp": datetime.now().isoformat()
        }
    
    def get_session_stats(self, session_id: str = None) -> Dict:
        """
        获取会话统计信息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            统计信息
        """
        return self.context_manager.get_session_stats(session_id)
    
    def clear_session(self, session_id: str = None) -> bool:
        """
        清空会话消息
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            是否成功
        """
        if session_id is None:
            session_id = self.current_session_id
        
        result = self.context_manager.clear_session(session_id)
        self.current_state = WorkflowState.IDLE
        self.current_intent = None
        return result
    
    def reset(self) -> None:
        """重置工作流状态"""
        self.current_state = WorkflowState.IDLE
        self.current_intent = None
        self.clear_session()
        logger.info("工作流已重置")
    
    def rename_session(self, session_id: str, title: str) -> bool:
        """重命名会话标题"""
        return self.context_manager.rename_session(session_id, title)

    def process_query_streaming(self, query: str, session_id: str = None):
        """
        process_query() 的生成器版本。

        Yields:
            ("progress", str)  — 意图识别 / 工具调用进度
            ("chunk",    str)  — 最终回答的逐词文本片段
            ("done",     dict) — 最终结果字典（与 process_query 返回结构相同）
        """
        if session_id is None:
            session_id = self.current_session_id

        try:
            self.current_state = WorkflowState.PROCESSING

            self.context_manager.add_message(
                role="user", content=query, session_id=session_id
            )

            file_path = self.context_manager.get_session_file(session_id)
            if file_path and not os.path.exists(file_path):
                logger.warning(f"文件已丢失: {file_path}，清除会话文件记录")
                self.context_manager.set_session_file(session_id, None)
                file_path = None

            # 获取增强上下文（含摘要）供 Agent 使用
            raw_ctx = self.context_manager.build_context_for_llm(session_id, max_messages=10)
            context_summary = next((m["content"] for m in raw_ctx if m["role"] == "system"), None)
            history = [m for m in raw_ctx if m["role"] != "system"]
            history = [m for m in history if not (m.get("role") == "user" and m.get("content") == query)]

            # P5: 扫描上一条含图表/表格的助手消息
            prev_analysis_hint = ""
            try:
                all_msgs = self.context_manager.get_messages(session_id)
                for msg in reversed(all_msgs):
                    if msg.get("role") == "assistant" and msg.get("metadata"):
                        meta = msg["metadata"]
                        charts = meta.get("charts", [])
                        tables = meta.get("tables", [])
                        if charts or tables:
                            parts = []
                            if charts:
                                parts.append(f"已生成图表: {', '.join(os.path.basename(c) for c in charts[:5])}")
                            if tables:
                                parts.append(f"已生成表格: {len(tables)} 个")
                            prev_analysis_hint = "; ".join(parts)
                            break
            except Exception:
                pass

            # 路由器预判
            CONFIDENCE_THRESHOLD = 0.6
            try:
                enhanced_query = self.context_manager.build_enhanced_query(query, session_id)
                intent_result = classify_query(enhanced_query)
                self._last_intent_result = intent_result
                if intent_result.confidence >= CONFIDENCE_THRESHOLD:
                    pre_domain = intent_result.domain
                    pre_logic  = intent_result.logic
                    label = f"{intent_result.primary}"
                    if pre_domain:
                        label += f" / {pre_domain}"
                    if pre_logic:
                        label += f" / {pre_logic}"
                    yield ("progress", f"🧭 意图识别: {label} (置信度 {intent_result.confidence:.0%})")
                else:
                    pre_domain = pre_logic = None
                    yield ("progress", f"🧭 意图识别: {intent_result.primary} (置信度低，跳过领域预判)")
            except Exception as e:
                logger.warning(f"[Router] classify_query 失败: {e}")
                pre_domain = pre_logic = None
                yield ("progress", "🧭 意图识别完成")

            # 委托 Agent 流式执行
            full_response = ""
            result = None

            for event_type, event_data in self.agent.run_streaming(
                query=query,
                file_path=file_path,
                session_messages=history,
                domain=pre_domain,
                logic=pre_logic,
                context_summary=context_summary,
                prev_analysis_hint=prev_analysis_hint,
            ):
                if event_type == "progress":
                    yield ("progress", event_data)
                elif event_type == "chunk":
                    full_response += event_data
                    yield ("chunk", event_data)
                elif event_type == "done":
                    result = event_data

            # 补全元信息
            if result is None:
                result = {"status": "error", "error": "Agent 未返回结果"}

            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())

            intent_str = result.get("intent", "RAG")
            try:
                self.current_intent = IntentType(intent_str if intent_str in ("RAG", "DATA") else "RAG")
            except ValueError:
                self.current_intent = IntentType.RAG
            self.current_state = WorkflowState.SUCCESS

            if result.get("status") == "success":
                self.context_manager.add_message(
                    role="assistant",
                    content=full_response,
                    intent=intent_str,
                    session_id=session_id,
                    metadata={
                        "sources": result.get("sources", []),
                        "charts": result.get("chart_files", []),
                        "tables": result.get("tables", []),
                        "tool_calls": result.get("tool_calls_log", [])
                    }
                )
                self.context_manager.auto_title_from_first_message(session_id)

            # P4: 自动触发后台上下文压缩（不阻塞当前响应）
            try:
                msg_count = self.context_manager.db.get_message_count(session_id)
                if msg_count >= self.context_manager.COMPRESS_THRESHOLD:
                    ctx = self.context_manager.get_session_context(session_id)
                    if ctx.context_summary is None:
                        import threading
                        threading.Thread(
                            target=self.context_manager.compress_context,
                            args=(session_id,), daemon=True
                        ).start()
                        logger.info(f"[Context] 后台压缩已触发 (消息数={msg_count})")
            except Exception as e:
                logger.warning(f"[Context] 自动压缩检查失败: {e}")

            yield ("done", result)

        except Exception as e:
            logger.error(f"流式查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR
            yield ("done", {
                "status": "error",
                "query": query,
                "error": f"处理失败: {str(e)}",
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id
            })

    def compress_context(self, session_id: str = None) -> Optional[str]:
        """
        压缩会话上下文
        
        Args:
            session_id: 会话ID，默认当前会话
            
        Returns:
            生成的摘要
        """
        return self.context_manager.compress_context(session_id)


_core_instance: Optional[OpsMindCore] = None


def get_core() -> OpsMindCore:
    """获取全局 OpsMindCore 实例"""
    global _core_instance
    if _core_instance is None:
        _core_instance = OpsMindCore()
    return _core_instance


def init_core() -> OpsMindCore:
    """初始化全局 OpsMindCore 实例"""
    global _core_instance
    _core_instance = OpsMindCore()
    return _core_instance


if __name__ == "__main__":
    print("=" * 70)
    print("OpsMind 中枢大脑 - 工作流演示（含上下文管理）")
    print("=" * 70)
    
    core = OpsMindCore()
    
    print(f"\n当前会话: {core.current_session_id}")
    
    session_id = core.create_session("测试会话")
    print(f"创建新会话: {session_id}")
    
    core.switch_session(session_id)
    
    test_cases = [
        {
            "name": "RAG 测试 - 询问流程",
            "query": "公司的请假流程是怎样的？",
        },
        {
            "name": "DATA 测试 - 无文件",
            "query": "帮我分析一下销售数据",
        },
    ]
    
    for i, test_case in enumerate(test_cases, 1):
        print(f"\n{'='*70}")
        print(f"Test {i}: {test_case['name']}")
        print(f"{'='*70}")
        
        query = test_case["query"]
        print(f"\nQuery: {query}")
        
        try:
            result = core.process_query(query)
            
            print(f"\nStatus: {result.get('status', 'N/A')}")
            print(f"Intent: {result.get('intent', 'N/A')}")
            print(f"Session: {result.get('session_id', 'N/A')}")
            
            if result["status"] == "success":
                if result.get("intent") == IntentType.RAG.value:
                    print(f"Answer: {result.get('answer', 'N/A')[:100]}...")
                elif result.get("intent") == IntentType.DATA.value:
                    print(f"Analysis: {result.get('response', 'N/A')[:100]}...")
            
            elif result["status"] == "waiting":
                print(f"Waiting: {result.get('message', 'N/A')}")
            
            elif result["status"] == "error":
                print(f"Error: {result.get('error', 'Unknown error')}")
            
            status = core.get_status()
            print(f"\nCurrent Status:")
            print(f"   State: {status['state']}")
            print(f"   Intent: {status['intent']}")
            print(f"   Session: {status['session_id']}")
            print(f"   Messages: {status['message_count']}")
        
        except Exception as e:
            print(f"Processing Error: {str(e)}")
    
    stats = core.get_session_stats()
    print(f"\n会话统计:")
    print(f"   消息数: {stats['message_count']}")
    print(f"   RAG 查询: {stats['rag_query_count']}")
    print(f"   DATA 查询: {stats['data_query_count']}")
    
    sessions = core.list_sessions()
    print(f"\n会话列表 ({len(sessions)} 个):")
    for s in sessions:
        print(f"   - {s['session_id']}: {s['title']}")
    
    print("\n" + "=" * 70)
    print("Demo Complete!")
    print("=" * 70)
    
    print("\nUsage Example:")
    print("""
from src.main_workflow import OpsMindCore

# Initialize
core = OpsMindCore()

# Create and switch session
session_id = core.create_session("新对话")
core.switch_session(session_id)

# Upload file (optional)
core.set_uploaded_file("sales_data.xlsx")

# Process query with context
result = core.process_query("分析销售趋势")

# Get session stats
stats = core.get_session_stats()

# List all sessions
sessions = core.list_sessions()
    """)
