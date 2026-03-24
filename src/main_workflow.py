"""
OpsMind 中枢大脑 - 工作流集成
将 router（意图识别）、knowledge_engine（知识库）、data_engine（数据分析）
整合为一个完整的工作流程
集成会话上下文管理功能
"""

import os
import sys
import logging
import inspect
from typing import Dict, Optional, Any, Tuple, List
from enum import Enum
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.router import get_intent, route_query, classify_query, IntentResult, Domain, LogicPattern
from src.services import ChromaKBEngine, DataAnalysisEngine, ChatAssistantEngine
from src.services.context_manager import ContextManager, SessionContext, get_context_manager
from src.agent import OpsMindAgent
from src.utils.chat_assets import (
    build_asset_timestamp,
    build_chart_items,
    build_table_items,
    build_tool_items,
)

load_dotenv()

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)


class IntentType(str, Enum):
    """意图类型枚举（一级路由）"""
    CHAT = "CHAT"
    RAG  = "RAG"
    DATA = "DATA"
    MIXED = "MIXED"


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

        self.context_manager = ContextManager(db_path=db_path)
        self.chat_engine: Optional[ChatAssistantEngine] = None
        self.kb_engine: Optional[ChromaKBEngine] = None
        self.data_engine: Optional[DataAnalysisEngine] = None
        self.agent: Optional[OpsMindAgent] = None

        self.current_state = WorkflowState.IDLE
        self.current_intent: Optional[IntentType] = None
        self._last_intent_result: Optional[IntentResult] = None  # 最近一次三维分类结果（保留备用）

        logger.info("OpsMind 中枢大脑初始化完成（会话管理已就绪，运行时引擎按需加载）")

    def _ensure_kb_engine(self) -> ChromaKBEngine:
        """按需初始化知识库引擎。"""
        if self.kb_engine is None:
            logger.info("按需初始化知识库引擎...")
            self.kb_engine = ChromaKBEngine(embedding_mode="api")
        return self.kb_engine

    def _ensure_chat_engine(self) -> ChatAssistantEngine:
        """按需初始化轻量聊天引擎。"""
        if self.chat_engine is None:
            logger.info("按需初始化轻量聊天引擎...")
            self.chat_engine = ChatAssistantEngine()
        return self.chat_engine

    def _ensure_data_engine(self) -> DataAnalysisEngine:
        """按需初始化数据分析引擎。"""
        if self.data_engine is None:
            logger.info("按需初始化数据分析引擎...")
            self.data_engine = DataAnalysisEngine(
                save_charts=True,
                charts_path=self.charts_path
            )
        return self.data_engine

    def _ensure_agent(self) -> OpsMindAgent:
        """按需初始化 ReAct Agent。"""
        if self.agent is None:
            logger.info("按需初始化 ReAct Agent...")
            self.agent = OpsMindAgent(
                knowledge_engine=self._ensure_kb_engine,
                data_engine=self._ensure_data_engine,
                charts_path=self.charts_path
            )
        return self.agent
    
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
            if file_path and os.path.exists(file_path) and self.data_engine is not None:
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
        if self.data_engine is not None:
            self.data_engine.charts_path = charts_path
        if self.agent is not None:
            self.agent.charts_path = charts_path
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
                "handler":        (
                    "CHAT Handler" if intent == IntentType.CHAT
                    else "RAG Handler" if intent == IntentType.RAG
                    else "DATA Handler"
                ),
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

    def _handle_chat_query(
        self,
        query: str,
        session_id: str = None,
        session_messages: Optional[List[Dict[str, Any]]] = None,
        status_callback=None,
    ) -> Dict[str, Any]:
        """
        处理纯聊天请求：直接走轻量对话模型，不进入工具链。
        """
        if session_id is None:
            session_id = self.current_session_id

        try:
            self.current_state = WorkflowState.PROCESSING
            logger.info(f"处理 CHAT 查询: {query}")

            has_file = self.context_manager.get_session_file(session_id) is not None
            result = self._ensure_chat_engine().chat(
                query=query,
                session_messages=session_messages,
                status_callback=status_callback,
                has_file=has_file,
            )

            self.current_state = WorkflowState.SUCCESS
            result["intent"] = IntentType.CHAT.value
            result["type"] = "纯聊天"
            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())
            return result
        except Exception as e:
            logger.error(f"CHAT 查询处理失败: {str(e)}", exc_info=True)
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.CHAT.value,
                "query": query,
                "type": "纯聊天",
                "error": str(e),
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }
    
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
            
            result = self._ensure_kb_engine().ask_knowledge_base(query)
            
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

    def _get_session_table_config(self, session_id: str) -> Optional[Dict[str, Any]]:
        """读取会话级宽表转换配置。"""
        session_meta = self.context_manager.db.get_session(session_id)
        meta = (session_meta or {}).get("metadata") or {}
        return meta.get("table_config")

    def _derive_route_capabilities(
        self,
        query: str,
        intent: IntentType,
        route_info: Dict[str, Any],
        has_file: bool,
    ) -> Dict[str, Any]:
        """
        兼容新旧路由结构，推断 mixed 编排所需能力信号。

        当 router 尚未返回 needs_kb/needs_data 时，使用轻量关键词兜底，
        避免 mixed 能力被并行开发阻塞。
        """
        needs_kb = route_info.get("needs_kb")
        needs_data = route_info.get("needs_data")
        mix_mode = route_info.get("mix_mode")

        normalized = query.lower()
        kb_keywords = (
            "制度", "流程", "规则", "政策", "规范", "口径",
            "依据", "标准", "阈值", "要求", "报销", "请假",
        )
        data_keywords = (
            "分析", "统计", "图表", "趋势", "异常", "核查",
            "检查", "对比", "数据", "表", "报表", "明细",
            "记录", "csv", "excel", "xlsx",
        )
        keyword_mixed = (
            any(keyword in normalized for keyword in kb_keywords)
            and any(keyword in normalized for keyword in data_keywords)
        )

        if needs_kb is None:
            needs_kb = intent == IntentType.RAG or keyword_mixed
        if needs_data is None:
            needs_data = intent == IntentType.DATA or (keyword_mixed and has_file)

        # 无文件时，只要语义上明确是“按规则分析数据”，也允许进入 mixed waiting 分支
        if keyword_mixed and has_file is False:
            needs_data = True

        if mix_mode is None and needs_kb and needs_data:
            mix_mode = "kb_then_data"

        return {
            "needs_kb": bool(needs_kb),
            "needs_data": bool(needs_data),
            "mix_mode": mix_mode,
        }

    def _apply_low_confidence_route_fallback(
        self,
        query: str,
        intent: IntentType,
        route_info: Dict[str, Any],
        *,
        has_file: bool,
    ) -> Tuple[IntentType, Dict[str, Any]]:
        """
        对低置信度 CHAT 结果做保守降级。

        当模型把“有文件的数据分析请求”低置信识别成 CHAT 时，优先转回 DATA，
        避免纯聊天分支吞掉本该进入分析链路的请求。
        """
        confidence = route_info.get("confidence")
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            return intent, route_info

        if intent != IntentType.CHAT or confidence >= 0.65 or not has_file:
            return intent, route_info

        normalized = query.lower()
        data_keywords = (
            "分析", "统计", "图表", "趋势", "异常", "核查",
            "检查", "对比", "数据", "表", "报表", "明细",
            "记录", "环比", "同比", "折线图", "柱状图",
        )
        if not any(keyword in normalized for keyword in data_keywords):
            return intent, route_info

        logger.info("低置信 CHAT 命中数据词且会话有文件，降级为 DATA 处理")
        return (
            IntentType.DATA,
            {
                **route_info,
                "primary": IntentType.DATA.value,
                "needs_data": True,
                "route_reason": "low_confidence_chat_demoted_to_data",
            },
        )

    def _build_business_context(self, query: str, kb_result: Dict[str, Any]) -> str:
        """将知识库结果压缩为可注入数据分析的业务上下文。"""
        answer = (kb_result.get("answer") or "").strip()
        if len(answer) > 1200:
            answer = answer[:1200] + "…（规则摘要已截断）"
        sources = kb_result.get("sources", []) or []
        sources_line = f"来源文档：{'、'.join(sources)}" if sources else "来源文档：未提供"

        return (
            "以下是与本次数据分析直接相关的企业规则/口径摘要，请在分析图表规划、指标解释和结论撰写时优先参考，"
            "不要与其冲突。\n"
            f"用户问题：{query}\n"
            f"{sources_line}\n"
            f"规则摘要：{answer}"
        )

    def _analyze_with_optional_business_context(
        self,
        data_engine: DataAnalysisEngine,
        file_path: str,
        query: str,
        *,
        domain: Optional[str],
        logic: Optional[str],
        business_context: str,
    ) -> Dict[str, Any]:
        """
        兼容 data_engine 新旧签名。

        若 analyze 已支持 business_context，则显式传入；否则平滑回退到旧接口。
        """
        analyze_sig = inspect.signature(data_engine.analyze)
        if "business_context" in analyze_sig.parameters:
            return data_engine.analyze(
                file_path,
                query,
                domain=domain,
                logic=logic,
                business_context=business_context,
            )
        return data_engine.analyze(file_path, query, domain=domain, logic=logic)

    def _handle_mixed_query(
        self,
        query: str,
        session_id: str,
        *,
        file_path: Optional[str],
        route_info: Dict[str, Any],
        status_callback=None,
    ) -> Dict[str, Any]:
        """
        最小 mixed 编排：优先 kb_then_data。

        先查询企业规则/口径，再将规则摘要作为 business_context 注入数据分析链路。
        无文件时返回等待态，同时保留规则摘要给用户。
        """
        if route_info.get("mix_mode") == "data_then_kb":
            return self._handle_mixed_data_then_kb(
                query=query,
                session_id=session_id,
                file_path=file_path,
                route_info=route_info,
                status_callback=status_callback,
            )

        self.current_state = WorkflowState.PROCESSING
        logger.info("处理 MIXED 查询: %s", query)

        domain = route_info.get("domain")
        logic = route_info.get("logic")
        tool_calls_log: List[Dict[str, Any]] = []

        if status_callback:
            status_callback("status", {"message": "先查询相关制度与业务口径..."})
            status_callback("tool", {"name": "query_knowledge_base", "status": "running"})

        kb_result = self._ensure_kb_engine().ask_knowledge_base(query)
        kb_success = kb_result.get("status") == "success"
        kb_error = kb_result.get("error")
        tool_calls_log.append({
            "name": "query_knowledge_base",
            "args": {"query": query},
            "status": "success" if kb_success else "error",
            **({"error": kb_error} if kb_error else {}),
        })

        if status_callback:
            event = {"name": "query_knowledge_base", "status": "done" if kb_success else "error"}
            if kb_error:
                event["errorMsg"] = kb_error
            status_callback("tool", event)

        if not kb_success:
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": kb_error or "知识库查询失败",
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
                "tool_calls_log": tool_calls_log,
                "sources": [],
                "logic": logic,
                "domain": domain,
            }

        business_context = self._build_business_context(query, kb_result)
        kb_answer = (kb_result.get("answer") or "").strip()
        kb_sources = kb_result.get("sources", []) or []

        if not file_path:
            self.current_state = WorkflowState.WAITING_FILE
            response = (
                "我先查到了和这次分析相关的制度/业务口径：\n\n"
                f"{kb_answer}\n\n"
                "如果你要我继续按这套规则核查数据，请上传 Excel 或 CSV 文件，我会继续做混合分析。"
            )
            return {
                "status": "waiting",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "message": "请上传 Excel 或 CSV 文件，我会按检索到的规则继续分析数据",
                "accepted_formats": [".xlsx", ".xls", ".csv"],
                "response": response,
                "answer": response,
                "sources": kb_sources,
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_engine = self._ensure_data_engine()
        data_engine.set_table_config(self._get_session_table_config(session_id))

        if status_callback:
            status_callback("status", {"message": "正在结合规则分析数据..."})
            status_callback("tool", {"name": "analyze_data", "status": "running"})

        data_result = self._analyze_with_optional_business_context(
            data_engine,
            file_path,
            query,
            domain=domain,
            logic=logic,
            business_context=business_context,
        )
        data_success = data_result.get("status") == "success"
        data_error = data_result.get("error")
        tool_calls_log.append({
            "name": "analyze_data",
            "args": {
                "file_path": file_path,
                "query": query,
                "domain": domain,
                "logic": logic,
            },
            "status": "success" if data_success else "error",
            **({"error": data_error} if data_error else {}),
        })

        if status_callback:
            event = {"name": "analyze_data", "status": "done" if data_success else "error"}
            if data_error:
                event["errorMsg"] = data_error
            status_callback("tool", event)

        if not data_success:
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": data_error or "数据分析失败",
                "answer": kb_answer,
                "sources": kb_sources,
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        mixed_intro = "规则依据摘要：\n" + kb_answer if kb_answer else ""
        data_response = data_result.get("response") or data_result.get("answer") or ""
        if mixed_intro and data_response:
            mixed_response = f"{mixed_intro}\n\n基于上述规则的数据分析结果：\n{data_response}"
        else:
            mixed_response = data_response or mixed_intro

        self.current_state = WorkflowState.SUCCESS
        return {
            **data_result,
            "status": "success",
            "intent": IntentType.MIXED.value,
            "type": "混合分析",
            "response": mixed_response,
            "answer": mixed_response,
            "sources": kb_sources,
            "tool_calls_log": tool_calls_log,
            "domain": domain,
            "logic": logic,
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
        }

    def _handle_mixed_data_then_kb(
        self,
        query: str,
        session_id: str,
        *,
        file_path: Optional[str],
        route_info: Dict[str, Any],
        status_callback=None,
    ) -> Dict[str, Any]:
        """先分析数据，再基于数据发现补充制度/规则核验。"""
        self.current_state = WorkflowState.PROCESSING
        logger.info("处理 MIXED 查询（data_then_kb）: %s", query)

        domain = route_info.get("domain")
        logic = route_info.get("logic")
        tool_calls_log: List[Dict[str, Any]] = []

        if not file_path:
            self.current_state = WorkflowState.WAITING_FILE
            response = (
                "要先做数据分析再核对制度/业务口径，请先上传 Excel 或 CSV 文件。\n\n"
                "收到文件后，我会先定位异常或关键指标，再去匹配相关规则并给出结论。"
            )
            return {
                "status": "waiting",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "message": "请上传 Excel 或 CSV 文件，我会先分析数据再结合规则校验",
                "accepted_formats": [".xlsx", ".xls", ".csv"],
                "response": response,
                "answer": response,
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_engine = self._ensure_data_engine()
        data_engine.set_table_config(self._get_session_table_config(session_id))

        if status_callback:
            status_callback("status", {"message": "先分析数据中的异常与关键指标..."})
            status_callback("tool", {"name": "analyze_data", "status": "running"})

        data_result = self._analyze_with_optional_business_context(
            data_engine,
            file_path,
            query,
            domain=domain,
            logic=logic,
            business_context="",
        )
        data_success = data_result.get("status") == "success"
        data_error = data_result.get("error")
        tool_calls_log.append({
            "name": "analyze_data",
            "args": {
                "file_path": file_path,
                "query": query,
                "domain": domain,
                "logic": logic,
            },
            "status": "success" if data_success else "error",
            **({"error": data_error} if data_error else {}),
        })

        if status_callback:
            event = {"name": "analyze_data", "status": "done" if data_success else "error"}
            if data_error:
                event["errorMsg"] = data_error
            status_callback("tool", event)

        if not data_success:
            self.current_state = WorkflowState.ERROR
            return {
                "status": "error",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "error": data_error or "数据分析失败",
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        data_response = (data_result.get("response") or data_result.get("answer") or "").strip()
        kb_query = query
        if data_response:
            kb_query = (
                f"{query}\n\n"
                "以下是这次数据分析得到的关键发现，请优先检索与这些发现相关的制度、规则、阈值或审批要求：\n"
                f"{data_response[:800]}"
            )

        if status_callback:
            status_callback("status", {"message": "正在补充相关制度与业务口径..."})
            status_callback("tool", {"name": "query_knowledge_base", "status": "running"})

        kb_result = self._ensure_kb_engine().ask_knowledge_base(kb_query)
        kb_success = kb_result.get("status") == "success"
        kb_error = kb_result.get("error")
        tool_calls_log.append({
            "name": "query_knowledge_base",
            "args": {"query": query},
            "status": "success" if kb_success else "error",
            **({"error": kb_error} if kb_error else {}),
        })

        if status_callback:
            event = {"name": "query_knowledge_base", "status": "done" if kb_success else "error"}
            if kb_error:
                event["errorMsg"] = kb_error
            status_callback("tool", event)

        if not kb_success:
            self.current_state = WorkflowState.SUCCESS
            mixed_response = (
                f"数据分析结果：\n{data_response}\n\n"
                f"补充说明：已完成数据分析，但在查询制度/业务口径时失败（{kb_error or '未知错误'}），"
                "因此暂时无法完成规则核对。"
            )
            return {
                **data_result,
                "status": "success",
                "intent": IntentType.MIXED.value,
                "query": query,
                "type": "混合分析",
                "response": mixed_response,
                "answer": mixed_response,
                "sources": [],
                "tool_calls_log": tool_calls_log,
                "logic": logic,
                "domain": domain,
                "timestamp": datetime.now().isoformat(),
                "session_id": session_id,
            }

        kb_answer = (kb_result.get("answer") or "").strip()
        kb_sources = kb_result.get("sources", []) or []
        kb_intro = "相关制度/口径依据：\n" + kb_answer if kb_answer else ""

        if data_response and kb_intro:
            mixed_response = f"数据分析结果：\n{data_response}\n\n{kb_intro}"
        else:
            mixed_response = data_response or kb_intro

        self.current_state = WorkflowState.SUCCESS
        return {
            **data_result,
            "status": "success",
            "intent": IntentType.MIXED.value,
            "type": "混合分析",
            "response": mixed_response,
            "answer": mixed_response,
            "sources": kb_sources,
            "tool_calls_log": tool_calls_log,
            "domain": domain,
            "logic": logic,
            "session_id": session_id,
            "timestamp": datetime.now().isoformat(),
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
            data_engine = self._ensure_data_engine()

            # 从 session metadata 读取用户确认的宽表转换配置
            session_meta = self.context_manager.db.get_session(session_id)
            table_config = (session_meta or {}).get("metadata") or {}
            data_engine.set_table_config(table_config.get("table_config"))

            logger.info(f"分析文件: {uploaded_file} (domain={domain}, logic={logic})")
            result = data_engine.analyze(uploaded_file, query, domain=domain, logic=logic)
            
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
    
    def process_query(self, query: str, session_id: str = None, status_callback=None) -> Dict[str, Any]:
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

            if status_callback:
                status_callback("status", {"message": "正在思考..."})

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

            # 获取会话历史（最近 10 条）供 Agent 使用
            history = self.context_manager.get_messages(session_id)[-10:]
            # 去掉刚刚添加的 user 消息（Agent 会自己拼接），避免重复
            history = [m for m in history if not (m.get("role") == "user" and m.get("content") == query)]

            # 先做一级意图识别，纯聊天直接短路；mixed 走显式编排。
            intent, route_info = self.recognize_intent(query)
            intent, route_info = self._apply_low_confidence_route_fallback(
                query=query,
                intent=intent,
                route_info=route_info,
                has_file=file_path is not None,
            )
            capabilities = self._derive_route_capabilities(
                query=query,
                intent=intent,
                route_info=route_info,
                has_file=file_path is not None,
            )
            if intent == IntentType.CHAT:
                result = self._handle_chat_query(
                    query=query,
                    session_id=session_id,
                    session_messages=history,
                    status_callback=status_callback,
                )
            elif (
                capabilities["needs_kb"]
                and capabilities["needs_data"]
                and capabilities.get("mix_mode") != "agent_decides"
            ):
                result = self._handle_mixed_query(
                    query=query,
                    session_id=session_id,
                    file_path=file_path,
                    route_info={**(route_info or {}), **capabilities},
                    status_callback=status_callback,
                )
            else:
                # 委托 Agent 执行 ReAct 循环
                result = self._ensure_agent().run(
                    query=query,
                    file_path=file_path,
                    session_messages=history,
                    progress_callback=status_callback,
                )

            # 补充会话/时间信息
            result["session_id"] = session_id
            result.setdefault("timestamp", datetime.now().isoformat())
            asset_ts = build_asset_timestamp(result.get("timestamp"))
            result["chart_items"] = build_chart_items(result, asset_ts)
            result["table_items"] = build_table_items(result, asset_ts)
            result["tool_items"] = build_tool_items(result.get("tool_calls_log", []))

            # 更新当前意图状态（兼容 get_status()）
            intent_str = result.get("intent", "RAG")
            try:
                self.current_intent = IntentType(
                    intent_str if intent_str in ("CHAT", "RAG", "DATA", "MIXED") else "RAG"
                )
            except ValueError:
                self.current_intent = IntentType.RAG
            result_status = result.get("status")
            if result_status == "waiting":
                self.current_state = WorkflowState.WAITING_FILE
            elif result_status == "error":
                self.current_state = WorkflowState.ERROR
            else:
                self.current_state = WorkflowState.SUCCESS

            # 保存助手回复到会话
            answer_content = result.get("response") or result.get("answer", "")
            if result.get("status") in ("success", "waiting") and answer_content:
                self.context_manager.add_message(
                    role="assistant",
                    content=answer_content,
                    intent=intent_str,
                    session_id=session_id,
                    metadata={
                        "sources": result.get("sources", []),
                        "charts": result.get("chart_items", []),
                        "tables": result.get("table_items", []),
                        "tool_calls": result.get("tool_calls_log", []),
                        "tools": result.get("tool_items", []),
                        "logic": result.get("logic"),
                        "domain": result.get("domain"),
                        "analysis_query": result.get("query") or query,
                        "data_shape": result.get("data_shape"),
                        "columns": result.get("columns", []),
                        "chart_plan": result.get("chart_plan"),
                        "table_plan": result.get("table_plan"),
                    }
                )
                self.context_manager.auto_title_from_first_message(session_id)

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
    
    def get_status(self, session_id: str = None) -> Dict[str, Any]:
        """
        获取当前工作流状态
        
        Returns:
            状态信息
        """
        if session_id is None:
            session_id = self.current_session_id

        session = self.context_manager.get_session_context(session_id)
        
        return {
            "state": self.current_state.value,
            "intent": self.current_intent.value if self.current_intent else None,
            "has_file": session.uploaded_file is not None,
            "file_path": session.uploaded_file,
            "session_id": session.session_id,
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
