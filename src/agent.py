"""
OpsMind ReAct Agent
通过 Tool Calling 实现动态决策的智能助手
替代固定 Pipeline 架构，让 LLM 自主选择分析路径
"""

import os
import sys
import json
import inspect
import logging
import threading
from time import monotonic
from typing import Dict, List, Optional, Any, Callable, Union, Tuple
from datetime import datetime

from openai import OpenAI
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.utils.llm_timeouts import (
    AGENT_TOTAL_TIMEOUT_SECONDS,
    LLM_TIMEOUT_SECONDS,
    MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS,
)
from src.utils.model_config import ModelRole, get_model, get_timeout
from src.utils.chat_assets import (
    build_response_blocks_from_markdown,
    normalize_chart_items,
    normalize_response_blocks,
    normalize_table_items,
    parse_response_blocks,
)

load_dotenv()

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Tool Schemas（DeepSeek function calling 格式）
# ─────────────────────────────────────────────────────────────────────────────

TOOLS: List[Dict] = [
    {
        "type": "function",
        "function": {
            "name": "query_knowledge_base",
            "description": (
                "查询企业知识库，适用于政策/制度/规范/流程等知识类问题。"
                "例如：请假流程、费用报销规定、考勤制度、安全规范等。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "用户的知识类问题"
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_data_info",
            "description": (
                "获取数据文件的基本信息（列名、数据类型、行数、前3行样本）。"
                "在执行数据分析前调用，帮助了解数据结构，以便更准确地进行后续分析。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "数据文件路径（.xlsx / .xls / .csv）"
                    }
                },
                "required": ["file_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "plan_analysis",
            "description": (
                "制定数据分析计划：确定需要生成的图表/表格类型及列映射配置。"
                "返回 chart_plan 和 table_plan，不渲染任何图表。"
                "调用前请先调用 get_data_info 了解数据结构。"
                "若 skip_charts 非空，说明部分图表因列映射失败被跳过，"
                "可修改 chart_plan 后再调用 execute_analysis。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "数据文件路径（.xlsx / .xls / .csv）"
                    },
                    "query": {
                        "type": "string",
                        "description": "具体的分析需求或问题"
                    },
                    "domain": {
                        "type": "string",
                        "description": (
                            "业务领域（可选）。可选值：FINANCE（财务）、GROWTH（增长）、"
                            "HR（人力资源）、GOVT（政务）"
                        )
                    },
                    "logic": {
                        "type": "string",
                        "description": (
                            "分析逻辑模式（可选）。可选值：ACHIEVING、COMPOSITION、FLOW、"
                            "DISTRIBUTION、TREND、CORRELATION、COMPARISON、"
                            "GEOSPATIAL、QUALITY、PROCESS"
                        )
                    }
                },
                "required": ["file_path", "query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_analysis",
            "description": (
                "执行数据分析：根据 plan_analysis 返回的计划渲染图表、生成表格、撰写洞察。"
                "必须先调用 plan_analysis 获得 chart_plan 和 table_plan，再调用此工具。"
                "此阶段不再做规划决策，直接执行并返回完整分析结果。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "数据文件路径（.xlsx / .xls / .csv）"
                    },
                    "query": {
                        "type": "string",
                        "description": "具体的分析需求或问题"
                    },
                    "chart_plan": {
                        "type": "object",
                        "description": "来自 plan_analysis 返回值的 chart_plan 字段，原样传入"
                    },
                    "table_plan": {
                        "type": "object",
                        "description": "来自 plan_analysis 返回值的 table_plan 字段，原样传入"
                    },
                    "domain": {
                        "type": "string",
                        "description": "业务领域（可选，与 plan_analysis 保持一致）"
                    },
                    "logic": {
                        "type": "string",
                        "description": "分析逻辑模式（可选，与 plan_analysis 保持一致）"
                    }
                },
                "required": ["file_path", "query", "chart_plan", "table_plan"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_db_schema",
            "description": (
                "获取当前 session 关联数据库的表结构。"
                "执行 SQL 查询前应先调用，确认可用的表和字段。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": "按表名关键词过滤（可选）"
                    },
                    "table_names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "指定要查看的表名列表（可选）"
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_sql",
            "description": (
                "对当前 session 关联的数据库执行只读 SELECT 查询。"
                "查询结果会自动注册为当前会话的数据集，可继续分析。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {
                        "type": "string",
                        "description": "要执行的 SELECT SQL 语句"
                    }
                },
                "required": ["sql"]
            }
        }
    }
]

# ── 动态注册 Skill 工具（OpenAI function calling 标准格式）──────────────────
# 从 registry 读取所有 Skill 定义并追加到 TOOLS 列表，
# 使 Agent 可以像调用普通工具一样直接触发完整分析 Skill。
from src.skills.registry import (  # noqa: E402
    SKILLS as _SKILL_DEFS,
    SKILL_INDEX as _SKILL_INDEX,
    to_tool_schema as _to_tool_schema,
)
TOOLS.extend([_to_tool_schema(s) for s in _SKILL_DEFS])


# ─────────────────────────────────────────────────────────────────────────────
# OpsMindAgent
# ─────────────────────────────────────────────────────────────────────────────

class OpsMindAgent:
    """
    OpsMind ReAct 智能代理

    通过 Tool Calling 循环动态决策，支持：
    - 知识库问答（RAG）
    - 数据分析（DATA）
    - 混合查询（MIXED）
    """

    def __init__(self,
                 knowledge_engine: Union[Any, Callable[[], Any]],
                 data_engine: Union[Any, Callable[[], Any]],
                 db_engine: Optional[Union[Any, Callable[[], Any]]] = None,
                 attach_data_file: Optional[Callable[[str, str], None]] = None,
                 charts_path: str = "./data/exports/charts",
                 max_iterations: int = 6):
        """
        初始化 Agent

        Args:
            knowledge_engine: 知识库引擎实例
            data_engine: DataAnalysisEngine 实例
            charts_path: 图表保存路径
            max_iterations: ReAct 最大迭代轮数
        """
        self.knowledge_engine = knowledge_engine
        self.data_engine = data_engine
        self.db_engine = db_engine
        self.attach_data_file = attach_data_file
        self.charts_path = charts_path
        self.max_iterations = max_iterations

        # 模型选择由 src/utils/model_config.py 统一管理（可通过 .env 逐角色覆盖）
        self.client: Optional[OpenAI] = None
        self._knowledge_engine_lock = threading.Lock()
        self._data_engine_lock = threading.Lock()
        self._db_engine_lock = threading.Lock()

        # 存储最近一次 analyze_data 完整结果，供 run() 合并到返回值
        self._last_analysis_result: Optional[Dict] = None
        self._last_db_query_result: Optional[Dict[str, Any]] = None
        self._analysis_memory_snapshot: Optional[Dict[str, Any]] = None

        logger.info("OpsMindAgent 初始化完成")

    def _resolve_lazy_dependency(self, attr_name: str, lock: threading.Lock):
        """按需解析懒加载依赖，并避免并发下重复初始化。"""
        dependency = getattr(self, attr_name)
        if not callable(dependency):
            return dependency

        with lock:
            dependency = getattr(self, attr_name)
            if callable(dependency):
                dependency = dependency()
                setattr(self, attr_name, dependency)
        return dependency

    def _get_knowledge_engine(self):
        """按需获取知识库引擎，允许传入工厂函数以避免冷启动阻塞。"""
        return self._resolve_lazy_dependency("knowledge_engine", self._knowledge_engine_lock)

    def _get_data_engine(self):
        """按需获取数据引擎，允许传入工厂函数以避免不必要初始化。"""
        return self._resolve_lazy_dependency("data_engine", self._data_engine_lock)

    def _get_db_engine(self):
        """按需获取数据库引擎。"""
        return self._resolve_lazy_dependency("db_engine", self._db_engine_lock)

    def _get_client(self) -> OpenAI:
        """按需创建 LLM 客户端，避免在构造阶段因缺 key 阻断整个链路。"""
        if self.client is None:
            api_key = os.getenv("DEEPSEEK_API_KEY")
            api_base = os.getenv("DEEPSEEK_API_BASE")
            if not api_key:
                raise ValueError("DEEPSEEK_API_KEY 未设置")
            self.client = OpenAI(api_key=api_key, base_url=api_base)
        return self.client

    # ─────────────────────────────────────────────────────────────────────────
    # 公开入口
    # ─────────────────────────────────────────────────────────────────────────

    def run(self,
            query: str,
            file_path: Optional[str] = None,
            session_id: Optional[str] = None,
            session_metadata: Optional[Dict[str, Any]] = None,
            session_messages: Optional[List[Dict]] = None,
            progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """
        入口分发器：根据请求类型选择最优执行路径。

        - direct_analysis：有文件 + 纯数据查询 → 直接执行三步（无 ReAct 开销）
        - react：混合/模糊/DB/知识库 → 完整 ReAct 循环兜底

        Returns:
            与原 pipeline 兼容的结果字典
        """
        self._last_analysis_result = None
        self._last_db_query_result = None
        self._analysis_memory_snapshot = None
        started_at = monotonic()

        strategy = self._classify_execution_strategy(query, file_path)
        logger.info(f"[Agent] 执行策略: {strategy}")

        if strategy == "direct_analysis":
            return self._run_direct_analysis(
                query, file_path, session_id,
                session_metadata, session_messages,
                progress_callback, started_at,
            )
        return self._run_react_loop(
            query, file_path, session_id,
            session_metadata, session_messages,
            progress_callback, started_at,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # 执行策略分类
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _classify_execution_strategy(query: str, file_path: Optional[str]) -> str:
        """
        基于上下文信号（规则驱动，无 LLM 开销）选择执行路径：

        direct_analysis — 文件已知 + 纯数据查询
        react          — 以下任一情况：
                         · 无文件
                         · 含知识库关键词（制度/政策/流程/报销等）
                         · 含数据库/SQL 关键词
                         · 含对话延续词（"刚才"/"上次"/"换个"）
        """
        if not file_path or not os.path.exists(file_path):
            return "react"

        q = query.lower()

        # 知识库信号
        _KB = {"请假", "规定", "制度", "政策", "流程", "报销", "考勤", "入职",
               "合同", "福利", "绩效", "差旅", "保密", "薪资", "奖金", "离职"}
        if any(kw in q for kw in _KB):
            return "react"

        # 数据库/SQL 信号
        _DB = {"sql", "数据库", "数据表", "select", "join", "schema", "表结构", "查库"}
        if any(kw in q for kw in _DB):
            return "react"

        # 延续性对话（引用上次结果）→ ReAct 可利用 analysis_memory
        _CONT = {"刚才", "上次", "之前", "换个", "换成", "改成", "那张", "那个图", "再加"}
        if any(kw in q for kw in _CONT):
            return "react"

        return "direct_analysis"

    # ─────────────────────────────────────────────────────────────────────────
    # 快速路径：直接执行 get_data_info → plan_analysis → execute_analysis
    # ─────────────────────────────────────────────────────────────────────────

    def _run_direct_analysis(
        self,
        query: str,
        file_path: Optional[str],
        session_id: Optional[str],
        session_metadata: Optional[Dict[str, Any]],
        session_messages: Optional[List[Dict]],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]],
        started_at: float,
    ) -> Dict[str, Any]:
        """
        快速执行路径，跳过 ReAct 开销。
        顺序调用三步工具，每步失败时优雅回退到 _run_react_loop。

        预期耗时：30-60s（vs ReAct 路径 120-240s）
        """
        session_metadata = dict(session_metadata or {})
        tool_calls_log: List[Dict] = []
        agent_trace: List[Dict[str, Any]] = []
        tools_used: List[str] = []
        raw_history = (session_messages or [])[-10:]
        self._analysis_memory_snapshot = self._extract_recent_analysis_memory(raw_history, file_path)

        def _fallback(reason: str) -> Dict[str, Any]:
            logger.warning(f"[Agent] 直接路径回退 ReAct: {reason}")
            return self._run_react_loop(
                query, file_path, session_id,
                session_metadata, session_messages,
                progress_callback, started_at,
            )

        # ── 步骤 1：读取数据结构（无 LLM 开销）─────────────────────────────
        self._record_trace(agent_trace, progress_callback,
                           "直接分析模式：读取数据文件结构", phase="direct_analysis")
        self._emit_progress(progress_callback, "status", {"message": "正在读取数据结构..."})
        self._emit_progress(progress_callback, "tool", {"name": "get_data_info", "status": "running"})

        data_info_str = self._handle_get_data_info(file_path)
        try:
            data_info = json.loads(data_info_str)
        except json.JSONDecodeError:
            return _fallback("get_data_info 返回非 JSON")

        tool_calls_log.append({"name": "get_data_info", "args": {"file_path": file_path},
                                "status": "success" if data_info.get("success") else "error"})
        tools_used.append("get_data_info")
        self._emit_progress(progress_callback, "tool",
                             {"name": "get_data_info",
                              "status": "done" if data_info.get("success") else "error"})

        if not data_info.get("success"):
            return _fallback(f"get_data_info 失败: {data_info.get('error')}")

        # ── 步骤 2：制定分析计划 ─────────────────────────────────────────────
        self._record_trace(agent_trace, progress_callback,
                           "直接分析模式：制定图表和表格分析计划", phase="direct_analysis")
        self._emit_progress(progress_callback, "status", {"message": "正在制定分析计划..."})
        self._emit_progress(progress_callback, "tool", {"name": "plan_analysis", "status": "running"})

        plan_str = self._handle_plan_analysis(
            file_path, query,
            progress_callback=progress_callback,
            agent_trace=agent_trace,
        )
        try:
            plan = json.loads(plan_str)
        except json.JSONDecodeError:
            return _fallback("plan_analysis 返回非 JSON")

        plan_ok = plan.get("success", False)
        tool_calls_log.append({"name": "plan_analysis",
                                "args": {"file_path": file_path, "query": query},
                                "status": "success" if plan_ok else "error"})
        tools_used.append("plan_analysis")
        self._emit_progress(progress_callback, "tool",
                             {"name": "plan_analysis",
                              "status": "done" if plan_ok else "error",
                              **({} if plan_ok else {"errorMsg": plan.get("error", "规划失败")})})

        if not plan_ok:
            return _fallback(f"plan_analysis 失败: {plan.get('error')}")

        if not plan.get("ok_charts") and not plan.get("ok_tables"):
            # 没有可渲染内容，交给 ReAct 让模型自行决策
            return _fallback("无可渲染图表/表格，交由 ReAct 处理")

        # ── 步骤 3：执行分析渲染 ─────────────────────────────────────────────
        self._record_trace(agent_trace, progress_callback,
                           "直接分析模式：渲染图表、生成表格与分析洞察", phase="direct_analysis")
        self._emit_progress(progress_callback, "status", {"message": "正在生成图表和分析洞察..."})
        self._emit_progress(progress_callback, "tool", {"name": "execute_analysis", "status": "running"})

        exec_str = self._handle_execute_analysis(
            file_path=file_path,
            query=query,
            chart_plan=plan.get("chart_plan", {}),
            table_plan=plan.get("table_plan", {}),
            progress_callback=progress_callback,
            agent_trace=agent_trace,
        )
        try:
            exec_result = json.loads(exec_str)
        except json.JSONDecodeError:
            return _fallback("execute_analysis 返回非 JSON")

        exec_ok = exec_result.get("success", False)
        tool_calls_log.append({"name": "execute_analysis", "args": {},
                                "status": "success" if exec_ok else "error"})
        tools_used.append("execute_analysis")
        self._emit_progress(progress_callback, "tool",
                             {"name": "execute_analysis",
                              "status": "done" if exec_ok else "error",
                              **({} if exec_ok else {"errorMsg": exec_result.get("error", "执行失败")})})

        # ── 步骤 4：取用洞察文本（data_engine 已生成）──────────────────────
        # _handle_execute_analysis 将完整结果写入 self._last_analysis_result，
        # 直接取出，避免额外 LLM 调用。
        final_text = ""
        if self._last_analysis_result:
            final_text = self._last_analysis_result.get("response", "")

        if not final_text:
            # 兜底：用摘要字段拼接
            parts = []
            charts = exec_result.get("charts_generated", [])
            tables = exec_result.get("table_types", [])
            insight = exec_result.get("insight_summary", "")
            if charts:
                parts.append(f"已生成图表：{', '.join(charts)}")
            if tables:
                parts.append(f"已生成表格：{', '.join(tables)}")
            if insight:
                parts.append(insight)
            final_text = "\n\n".join(parts) if parts else "分析已完成，请查看上方图表和表格。"

        self._record_trace(agent_trace, progress_callback,
                           "直接分析模式：分析完成", phase="direct_analysis")
        self._emit_final_answer_events(final_text, tools_used, progress_callback)
        return self._build_result(final_text, tools_used, tool_calls_log,
                                   agent_trace=agent_trace, response_streamed=True)

    # ─────────────────────────────────────────────────────────────────────────
    # 兜底路径：完整 ReAct 循环
    # ─────────────────────────────────────────────────────────────────────────

    def _run_react_loop(
        self,
        query: str,
        file_path: Optional[str],
        session_id: Optional[str],
        session_metadata: Optional[Dict[str, Any]],
        session_messages: Optional[List[Dict]],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]],
        started_at: float,
    ) -> Dict[str, Any]:
        """
        完整 ReAct 工具调用循环。处理复杂/混合/延续性请求。
        对简单请求而言是备用路径（_run_direct_analysis 失败时的兜底）。
        """
        tool_calls_log: List[Dict] = []
        agent_trace: List[Dict[str, Any]] = []
        tools_used: List[str] = []
        # 方案 A：重复调用指纹集合，key = (tool_name, sorted_args_json)
        call_fingerprints: set = set()

        # ── 构建初始 messages ────────────────────────────────────────────────
        session_metadata = dict(session_metadata or {})
        system_prompt = self._build_system_prompt(file_path, session_metadata)
        raw_history = (session_messages or [])[-10:]
        self._analysis_memory_snapshot = self._extract_recent_analysis_memory(raw_history, file_path)
        analysis_memory_message = self._build_analysis_memory_message(self._analysis_memory_snapshot)
        # 只保留 role/content 字段，去除数据库附加字段（id, session_id, metadata 等）
        history = [
            {"role": m["role"], "content": m.get("content") or ""}
            for m in raw_history
            if m.get("role") in ("user", "assistant", "system") and m.get("content")
        ]

        messages: List[Dict] = [
            {"role": "system", "content": system_prompt},
            *([analysis_memory_message] if analysis_memory_message else []),
            *history,
            {"role": "user", "content": query}
        ]

        # ── ReAct 循环 ───────────────────────────────────────────────────────
        for iteration in range(self.max_iterations):
            remaining_budget = self._remaining_agent_budget(started_at)
            if remaining_budget <= 0:
                logger.warning(f"[Agent] 达到总时限 {AGENT_TOTAL_TIMEOUT_SECONDS}s，停止继续迭代")
                break

            logger.info(f"[Agent] 第 {iteration + 1} 轮 LLM 调用")
            self._record_trace(
                agent_trace,
                progress_callback,
                f"第 {iteration + 1} 轮推理：分析当前问题并决定下一步动作。",
                phase="agent_loop",
            )
            self._emit_progress(
                progress_callback,
                "status",
                {"message": "正在分析问题并规划下一步..."}
                if iteration == 0
                else {"message": "正在继续推理并决定下一步..."},
            )

            llm_messages = self._prepare_messages_for_llm(messages)
            response = self._get_client().chat.completions.create(
                model=get_model(ModelRole.PLAN),
                messages=llm_messages,
                tools=TOOLS,
                tool_choice="auto",
                max_tokens=2000,
                timeout=min(get_timeout(ModelRole.PLAN), remaining_budget),
            )

            msg = response.choices[0].message

            # 无工具调用 → 终止，使用当前回复作为最终答案
            if not msg.tool_calls:
                final_text = msg.content or ""
                logger.info(f"[Agent] 完成，无工具调用，直接回复")
                self._record_trace(
                    agent_trace,
                    progress_callback,
                    "本轮无需继续调用工具，开始整理最终回答。",
                    phase="agent_loop",
                )
                self._emit_final_answer_events(
                    final_text,
                    tools_used,
                    progress_callback,
                )
                return self._build_result(
                    final_text,
                    tools_used,
                    tool_calls_log,
                    agent_trace=agent_trace,
                    response_streamed=True,
                )

            # 追加 assistant 消息（含 tool_calls）
            assistant_message = {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments
                        }
                    }
                    for tc in msg.tool_calls
                ]
            }
            if msg.content is not None:
                assistant_message["content"] = msg.content
            messages.append(assistant_message)

            # ── 执行所有工具调用 ─────────────────────────────────────────────
            failed_tool_reflections: List[str] = []
            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}

                logger.info(f"[Agent] 调用工具: {tool_name}, 参数: {args}")
                self._record_trace(
                    agent_trace,
                    progress_callback,
                    f"准备调用工具 `{tool_name}`。",
                    phase="tool_dispatch",
                )
                self._emit_progress(
                    progress_callback,
                    "tool",
                    {"name": tool_name, "status": "running"},
                )
                self._emit_progress(
                    progress_callback,
                    "status",
                    {"message": self._tool_status_message(tool_name)},
                )

                # 方案 A：重复调用检测，相同 (工具名, 参数) 直接拦截，不实际执行
                fingerprint = (tool_name, json.dumps(args, sort_keys=True))
                remaining_budget = self._remaining_agent_budget(started_at)
                if remaining_budget <= MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS:
                    logger.warning("[Agent] 剩余预算不足，停止开启新工具调用")
                    self._record_trace(
                        agent_trace,
                        progress_callback,
                        "剩余预算不足，停止新的工具调用，转入结论整理。",
                        phase="guardrail",
                        level="warning",
                    )
                    tool_result = json.dumps(
                        {"error": "剩余处理时间不足，已停止新的工具调用，请基于已有结果给出结论。"},
                        ensure_ascii=False
                    )
                elif fingerprint in call_fingerprints:
                    logger.warning(f"[Agent] 重复调用拦截: {tool_name}，参数与上次完全相同，跳过执行")
                    self._record_trace(
                        agent_trace,
                        progress_callback,
                        f"检测到 `{tool_name}` 重复调用，已跳过并要求重新决策。",
                        phase="guardrail",
                        level="warning",
                    )
                    tool_result = json.dumps(
                        {"error": "已重复调用相同参数，本次跳过。请换用不同参数或直接给出结论。"},
                        ensure_ascii=False
                    )
                else:
                    call_fingerprints.add(fingerprint)
                    tool_result = self._execute_tool(
                        tool_name,
                        args,
                        file_path,
                        session_id=session_id,
                        session_metadata=session_metadata,
                        progress_callback=progress_callback,
                        agent_trace=agent_trace,
                    )

                # 方案 B：修复 status 判断，兼容 {"success": false} 和 {"error": ...} 两种格式
                try:
                    _rd = json.loads(tool_result) if tool_result else {}
                except json.JSONDecodeError:
                    _rd = {}
                _is_error = bool(_rd.get("error")) or (_rd.get("success") is False)

                # 记录审计日志
                log_entry = {
                    "name": tool_name,
                    "args": args,
                    "status": "error" if _is_error else "success"
                }
                tool_calls_log.append(log_entry)
                if tool_name not in tools_used:
                    tools_used.append(tool_name)

                tool_event = {
                    "name": tool_name,
                    "status": "error" if _is_error else "done",
                }
                if _is_error:
                    tool_event["errorMsg"] = _rd.get("error", "工具执行失败")
                    failed_tool_reflections.append(f"{tool_name}: {tool_event['errorMsg']}")
                    self._record_trace(
                        agent_trace,
                        progress_callback,
                        f"工具 `{tool_name}` 执行失败：{tool_event['errorMsg']}",
                        phase="tool_result",
                        level="warning",
                    )
                else:
                    self._record_trace(
                        agent_trace,
                        progress_callback,
                        f"工具 `{tool_name}` 执行完成，已拿到结果。",
                        phase="tool_result",
                    )
                self._emit_progress(progress_callback, "tool", tool_event)

                # 追加 tool result 消息
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": tool_result
                })

            if failed_tool_reflections:
                reflection_text = "\n".join(f"- {item}" for item in failed_tool_reflections)
                messages.append({
                    "role": "system",
                    "content": (
                        "系统提示：上一轮工具调用失败，请先反思失败原因再决定下一步。\n"
                        f"{reflection_text}\n"
                        "优先修正参数、补齐缺失信息、改用其他工具，或直接基于已有结果回答；不要重复调用相同参数。"
                    )
                })

        # 超过最大迭代次数，强制最后一次调用（不带工具）
        logger.warning(f"[Agent] 达到最大迭代次数 {self.max_iterations}，强制终止")
        self._record_trace(
            agent_trace,
            progress_callback,
            f"达到最大迭代次数 {self.max_iterations}，停止继续调用工具并整理当前结果。",
            phase="guardrail",
            level="warning",
        )

        # 方案 D：压缩 messages 中的 tool result 噪声，提取成功/失败摘要，避免 LLM 在嘈杂上下文中生成低质量结论
        tool_summaries = []
        for m in messages:
            if m.get("role") != "tool":
                continue
            try:
                c = json.loads(m.get("content", "{}"))
            except json.JSONDecodeError:
                c = {}
            if c.get("error"):
                tool_summaries.append(f"[失败] {c['error']}")
            elif c.get("success") is False:
                tool_summaries.append(f"[失败] {c.get('error', '工具执行失败')}")
            else:
                parts = []
                if c.get("insight_summary"):
                    parts.append(c["insight_summary"][:300])
                if c.get("answer"):
                    parts.append(c["answer"][:300])
                if c.get("status") == "success" and not parts:
                    parts.append("工具执行成功")
                if parts:
                    tool_summaries.append(f"[成功] {''.join(parts)}")

        summary_text = "\n".join(tool_summaries) if tool_summaries else "无有效工具结果"
        self._emit_progress(
            progress_callback,
            "status",
            {"message": "正在整理最终回答..."},
        )
        self._record_trace(
            agent_trace,
            progress_callback,
            "开始汇总已有结果并生成最终回答。",
            phase="finalize",
        )
        remaining_budget = self._remaining_agent_budget(started_at)
        if remaining_budget <= MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS:
            final_text = (
                "本次处理已达到时限，我先基于已完成步骤给出阶段性结论：\n"
                f"{summary_text}\n\n"
                "如果需要，我可以在下一轮继续聚焦某个具体问题。"
            )
            self._emit_final_answer_events(
                final_text,
                tools_used,
                progress_callback,
            )
            return self._build_result(
                final_text,
                tools_used,
                tool_calls_log,
                agent_trace=agent_trace,
                response_streamed=True,
            )

        messages.append({
            "role": "user",
            "content": (
                f"工具执行摘要如下：\n{summary_text}\n\n"
                "请停止继续调用工具。请优先基于成功结果给出最终综合回答；"
                "若证据不足，明确说明缺口、已失败原因、缺少哪些前置条件或参数，以及需要用户补充的信息；"
                "不要重试任何工具，也不要重复之前失败的参数。"
            )
        })

        final_messages = self._prepare_messages_for_llm(messages)
        final_response = self._get_client().chat.completions.create(
            model=get_model(ModelRole.SYNTHESIS),
            messages=final_messages,
            temperature=0.2,
            max_tokens=2000,
            timeout=min(get_timeout(ModelRole.SYNTHESIS), remaining_budget),
        )
        final_text = final_response.choices[0].message.content or ""
        self._emit_final_answer_events(
            final_text,
            tools_used,
            progress_callback,
        )

        return self._build_result(
            final_text,
            tools_used,
            tool_calls_log,
            agent_trace=agent_trace,
            response_streamed=True,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # 工具执行分发
    # ─────────────────────────────────────────────────────────────────────────

    def _execute_tool(
        self,
        name: str,
        args: Dict,
        file_path: Optional[str],
        session_id: Optional[str] = None,
        session_metadata: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        agent_trace: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """
        分发工具调用，返回 JSON 字符串

        file_path 是会话级默认文件，工具参数中的 file_path 优先
        """
        try:
            if name == "query_knowledge_base":
                return self._handle_query_knowledge_base(
                    args.get("query", ""),
                    session_metadata=session_metadata,
                )

            elif name == "get_data_info":
                fp = args.get("file_path") or file_path
                if not fp:
                    return json.dumps({"error": "未提供文件路径，请先上传数据文件"}, ensure_ascii=False)
                return self._handle_get_data_info(fp)

            elif name == "plan_analysis":
                fp = args.get("file_path") or file_path
                if not fp:
                    return json.dumps({"error": "未提供文件路径，请先上传数据文件"}, ensure_ascii=False)
                return self._handle_plan_analysis(
                    file_path=fp,
                    query=args.get("query", ""),
                    domain=args.get("domain"),
                    logic=args.get("logic"),
                    progress_callback=progress_callback,
                    agent_trace=agent_trace,
                )

            elif name == "execute_analysis":
                fp = args.get("file_path") or file_path
                if not fp:
                    return json.dumps({"error": "未提供文件路径，请先上传数据文件"}, ensure_ascii=False)
                if not args.get("chart_plan") or not args.get("table_plan"):
                    return json.dumps(
                        {"error": "缺少 chart_plan 或 table_plan，请先调用 plan_analysis 获取分析计划"},
                        ensure_ascii=False,
                    )
                return self._handle_execute_analysis(
                    file_path=fp,
                    query=args.get("query", ""),
                    chart_plan=args.get("chart_plan", {}),
                    table_plan=args.get("table_plan", {}),
                    domain=args.get("domain"),
                    logic=args.get("logic"),
                    progress_callback=progress_callback,
                    agent_trace=agent_trace,
                )

            elif name == "get_db_schema":
                if not session_id:
                    return json.dumps({"error": "缺少 session_id，无法访问数据库"}, ensure_ascii=False)
                return self._handle_get_db_schema(
                    session_id=session_id,
                    session_metadata=session_metadata or {},
                    keyword=args.get("keyword"),
                    table_names=args.get("table_names"),
                )

            elif name == "execute_sql":
                if not session_id:
                    return json.dumps({"error": "缺少 session_id，无法执行数据库查询"}, ensure_ascii=False)
                return self._handle_execute_sql(
                    sql=args.get("sql", ""),
                    session_id=session_id,
                    session_metadata=session_metadata or {},
                    progress_callback=progress_callback,
                    agent_trace=agent_trace,
                )

            elif name in _SKILL_INDEX:
                return self._handle_invoke_skill(
                    skill_name=name,
                    args=args,
                    file_path=file_path,
                    progress_callback=progress_callback,
                    agent_trace=agent_trace,
                )

            else:
                return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)

        except Exception as e:
            logger.error(f"[Agent] 工具 {name} 执行异常: {e}", exc_info=True)
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def _emit_progress(
        self,
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]],
        event_type: str,
        payload: Dict[str, Any],
    ) -> None:
        """向调用方发送粗粒度执行进度事件。"""
        if progress_callback is None:
            return
        try:
            progress_callback(event_type, payload)
        except Exception:
            logger.debug("[Agent] progress_callback 发送失败", exc_info=True)

    def _record_trace(
        self,
        agent_trace: Optional[List[Dict[str, Any]]],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]],
        message: str,
        *,
        phase: str,
        level: str = "info",
    ) -> None:
        entry = {
            "message": message,
            "phase": phase,
            "level": level,
            "timestamp": datetime.now().strftime("%H:%M:%S"),
        }
        if agent_trace is not None:
            agent_trace.append(entry)
        self._emit_progress(progress_callback, "agent_trace", entry)

    @staticmethod
    def _remaining_agent_budget(started_at: float) -> float:
        """返回当前 ReAct 循环剩余预算（秒）。"""
        return max(0.0, AGENT_TOTAL_TIMEOUT_SECONDS - (monotonic() - started_at))

    @staticmethod
    def _compress_old_tool_result(content: str) -> str:
        """
        将已消费的旧 tool result 压缩为关键字段摘要。
        保留状态/结构信息，丢弃大体积内容（chart_plan、table_plan、详细列表等）。
        """
        try:
            data = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return (content[:800] + "…[已压缩]") if len(content) > 800 else content

        # 失败结果体积小，直接保留
        if data.get("error") or data.get("success") is False:
            return content

        # 保留核心状态字段
        keep_keys = {
            "success", "status", "error",
            "rows", "columns", "data_shape",
            "ok_charts", "skip_charts", "ok_tables",
            "charts_generated", "failed_charts", "table_types",
            "mode", "filename", "truncated",
        }
        summary: Dict[str, Any] = {k: v for k, v in data.items() if k in keep_keys}

        # insight / answer 保留前 200 字
        for text_key in ("insight_summary", "answer"):
            if text_key in data:
                val = str(data[text_key])
                summary[text_key] = val[:200] + "…" if len(val) > 200 else val

        summary["_compressed"] = True
        return json.dumps(summary, ensure_ascii=False)

    @staticmethod
    def _prepare_messages_for_llm(messages: List[Dict]) -> List[Dict]:
        """
        每次发送给 LLM 前调用：
        - 找出所有 role=tool 的消息
        - 保留最近 2 条原文不动（LLM 当前决策依赖最新结果）
        - 超过阈值（1500 字符）的旧 tool 消息 → 提取摘要，防止 context 污染
        """
        COMPRESS_THRESHOLD = 1500
        KEEP_RECENT = 2

        tool_indices = [i for i, m in enumerate(messages) if m.get("role") == "tool"]
        compress_set = set(tool_indices[:-KEEP_RECENT]) if len(tool_indices) > KEEP_RECENT else set()

        result: List[Dict] = []
        for i, msg in enumerate(messages):
            if i in compress_set and len(msg.get("content", "")) > COMPRESS_THRESHOLD:
                compressed = OpsMindAgent._compress_old_tool_result(msg["content"])
                result.append({**msg, "content": compressed})
            else:
                result.append(msg)
        return result

    @staticmethod
    def _merge_asset_items(
        existing_items: Optional[List[Dict[str, Any]]],
        generated_items: Optional[List[Dict[str, Any]]],
        *,
        key_fields: Tuple[str, ...],
    ) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen = set()
        for items in (existing_items or [], generated_items or []):
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = tuple(item.get(field) for field in key_fields)
                if all(part is None for part in key):
                    key = ("__fallback__", json.dumps(item, ensure_ascii=False, sort_keys=True, default=str))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(item)
        return merged

    @staticmethod
    def _merge_response_blocks(
        existing_blocks: Optional[List[Dict[str, Any]]],
        generated_blocks: Optional[List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        merged: List[Dict[str, Any]] = []
        seen = set()
        for blocks in (existing_blocks or [], generated_blocks or []):
            if not isinstance(blocks, list):
                continue
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                block_type = block.get("type")
                if block_type == "paragraph":
                    key = (block_type, block.get("content"))
                elif block_type in {"chart_ref", "table_ref"}:
                    key = (block_type, block.get("ref"))
                else:
                    key = ("__fallback__", json.dumps(block, ensure_ascii=False, sort_keys=True, default=str))
                if key in seen:
                    continue
                seen.add(key)
                merged.append(block)
        return merged

    @staticmethod
    def _extract_recent_analysis_memory(
        raw_history: List[Dict[str, Any]],
        current_file_path: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """提取最近一次分析记忆，并为图表/表格生成可复用的稳定 memory refs。

        若 current_file_path 与历史消息中记录的 file_path 不同，跳过该消息，
        避免跨文件串流（切换文件时引用上一份文件的图表）。
        """
        for message in reversed(raw_history):
            if message.get("role") != "assistant":
                continue

            metadata = message.get("metadata") or {}

            # 文件隔离：若当前有文件，只复用同一文件的分析记忆
            if current_file_path:
                msg_file = metadata.get("file_path")
                if msg_file and msg_file != current_file_path:
                    continue

            chart_plan = metadata.get("chart_plan") or {}
            table_plan = metadata.get("table_plan") or {}
            charts = normalize_chart_items(metadata.get("charts"))
            tables = normalize_table_items(metadata.get("tables"))
            blocks = normalize_response_blocks(
                metadata.get("response_blocks"),
                content=message.get("content") or "",
                charts=charts,
                tables=tables,
            )
            if not chart_plan and not table_plan and not charts and not tables and not blocks:
                continue

            chart_alias_map: Dict[str, str] = {}
            aliased_charts: List[Dict[str, Any]] = []
            for index, chart in enumerate(charts):
                original_ref = chart.get("ref") or chart.get("chart_type") or chart.get("filename")
                memory_ref = f"memory_latest_chart_{index}"
                if original_ref:
                    chart_alias_map[str(original_ref)] = memory_ref
                aliased_chart = {
                    **chart,
                    "ref": memory_ref,
                    "memory_scope": "current_session",
                }
                aliased_charts.append(aliased_chart)

            table_alias_map: Dict[str, str] = {}
            aliased_tables: List[Dict[str, Any]] = []
            for index, table in enumerate(tables):
                original_ref = table.get("ref") or table.get("table_type") or table.get("filename")
                memory_ref = f"memory_latest_table_{index}"
                if original_ref:
                    table_alias_map[str(original_ref)] = memory_ref
                aliased_table = {
                    **table,
                    "ref": memory_ref,
                    "memory_scope": "current_session",
                }
                aliased_tables.append(aliased_table)

            aliased_blocks: List[Dict[str, Any]] = []
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                next_block = dict(block)
                if next_block.get("type") == "chart_ref" and next_block.get("ref") is not None:
                    next_block["ref"] = chart_alias_map.get(str(next_block["ref"]), next_block["ref"])
                if next_block.get("type") == "table_ref" and next_block.get("ref") is not None:
                    next_block["ref"] = table_alias_map.get(str(next_block["ref"]), next_block["ref"])
                aliased_blocks.append(next_block)

            return {
                "analysis_query": metadata.get("analysis_query"),
                "data_shape": metadata.get("data_shape"),
                "columns": metadata.get("columns", []),
                "domain": metadata.get("domain"),
                "logic": metadata.get("logic"),
                "chart_plan": chart_plan,
                "table_plan": table_plan,
                "chart_items": aliased_charts,
                "table_items": aliased_tables,
                "response_blocks": aliased_blocks,
            }

        return None

    @staticmethod
    def _build_analysis_memory_message(snapshot: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
        """将最近一次分析记忆注入 system context，让 Agent 能复用旧图和旧配置。"""
        if not snapshot:
            return None

        visual_memory = {
            "chart_refs": [
                {
                    "ref": item.get("ref"),
                    "chart_type": item.get("chart_type"),
                    "filename": item.get("filename"),
                }
                for item in snapshot.get("chart_items", []) or []
            ],
            "table_refs": [
                {
                    "ref": item.get("ref"),
                    "table_type": item.get("table_type"),
                    "filename": item.get("filename"),
                }
                for item in snapshot.get("table_items", []) or []
            ],
            "response_blocks": snapshot.get("response_blocks", []),
        }

        memory_payload = {
            "analysis_query": snapshot.get("analysis_query"),
            "data_shape": snapshot.get("data_shape"),
            "columns": snapshot.get("columns", []),
            "domain": snapshot.get("domain"),
            "logic": snapshot.get("logic"),
            "chart_plan": snapshot.get("chart_plan", {}),
            "table_plan": snapshot.get("table_plan", {}),
            "visual_memory": visual_memory,
        }
        return {
            "role": "system",
            "content": (
                "以下是当前会话最近一次数据分析的结构化记忆。"
                "如果用户提出“换成折线图”“沿用上次分析”“把上次那张图拿出来”“对比之前那张图”这类延续性请求，"
                "请优先复用这些图表/表格 memory refs 与已有分析配置，而不是从零开始规划。"
                "当你希望把旧图或旧表重新带到当前回答里时，请直接在回答中使用对应的 [[chart_ref:...]] 或 [[table_ref:...]] 标记。\n"
                f"{json.dumps(memory_payload, ensure_ascii=False)}"
            ),
        }

    def _tool_status_message(self, tool_name: str) -> str:
        """将工具名转换成更友好的执行状态文案。"""
        return {
            "query_knowledge_base": "正在查询知识库...",
            "get_data_info": "正在读取数据结构...",
            "plan_analysis": "正在规划分析步骤...",
            "execute_analysis": "正在生成图表、表格与洞察...",
            "get_db_schema": "正在读取数据库表结构...",
            "execute_sql": "正在执行数据库查询...",
        }.get(tool_name, f"正在执行 {tool_name} ...")

    def _emit_final_answer_events(
        self,
        final_text: str,
        tools_used: List[str],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]],
    ) -> None:
        """在返回结果前，先把最终回答以 token 事件推给前端。"""
        intent = self._infer_intent(tools_used)
        domain = self._last_analysis_result.get("domain") if self._last_analysis_result else None
        logic = self._last_analysis_result.get("logic") if self._last_analysis_result else None

        self._emit_progress(
            progress_callback,
            "intent",
            {
                "primary": intent,
                "domain": domain,
                "logic": logic,
            },
        )
        self._emit_progress(
            progress_callback,
            "status",
            {"message": "正在生成最终回答..."},
        )

        if not final_text:
            return

        chunk_size = 24
        for i in range(0, len(final_text), chunk_size):
            self._emit_progress(
                progress_callback,
                "token",
                {"content": final_text[i:i + chunk_size]},
            )

    # ─────────────────────────────────────────────────────────────────────────
    # 工具处理器
    # ─────────────────────────────────────────────────────────────────────────

    def _handle_query_knowledge_base(
        self,
        query: str,
        session_metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """调用知识库引擎查询知识库，返回裁剪后的 JSON"""
        metadata_filters: Dict[str, Any] = {}
        priority = ["enterprise", "system"]
        session_meta = dict(session_metadata or {})
        user_id = str(session_meta.get("__user_id") or "").strip()
        if user_id and not bool(session_meta.get("__is_admin")):
            metadata_filters["uploaded_by"] = user_id

        knowledge_engine = self._get_knowledge_engine()
        ask_knowledge_base = knowledge_engine.ask_knowledge_base
        kb_kwargs: Dict[str, Any] = {}

        try:
            kb_signature = inspect.signature(ask_knowledge_base)
        except (TypeError, ValueError):
            kb_signature = None

        if kb_signature is not None:
            accepts_kwargs = any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in kb_signature.parameters.values()
            )
            if accepts_kwargs or "metadata_filters" in kb_signature.parameters:
                kb_kwargs["metadata_filters"] = metadata_filters or None
            if accepts_kwargs or "collection_priority" in kb_signature.parameters:
                kb_kwargs["collection_priority"] = priority

        result = ask_knowledge_base(query, **kb_kwargs)

        answer = result.get("answer") or ""
        # 裁剪到 800 字符，避免 context 过长
        if len(answer) > 800:
            answer = answer[:800] + "…（内容已截断）"

        payload = {
            "status": result.get("status", "error"),
            "answer": answer,
            "sources": result.get("sources", [])
        }
        return json.dumps(payload, ensure_ascii=False)

    def _handle_get_data_info(self, file_path: str) -> str:
        """
        加载数据并返回结构化摘要（列名、类型、缺失率、唯一值数、高基数标记）。
        不对结果进行截断——返回精简结构化 JSON，让 LLM 获得足够信息做决策。
        """
        if not os.path.exists(file_path):
            return json.dumps(
                {"success": False, "error": f"文件不存在: {file_path}"},
                ensure_ascii=False
            )

        try:
            df = self._get_data_engine().load_data(file_path)
            n = len(df)
            col_info = []
            for col in df.columns:
                missing_pct = round(float(df[col].isnull().mean() * 100), 1)
                unique_count = int(df[col].nunique(dropna=True))
                col_info.append({
                    "name": col,
                    "dtype": str(df[col].dtype),
                    "missing_pct": missing_pct,
                    "unique_count": unique_count,
                    # 分类列唯一值超过 30 → 高基数，不宜直接用作 x 轴
                    "high_cardinality": bool(
                        df[col].dtype == object and unique_count > 30
                    ),
                })

            # 样本行（最多 3 行），超宽表（列数 > 20）则省略
            sample = [] if len(df.columns) > 20 else df.head(3).to_dict(orient="records")

            return json.dumps(
                {
                    "success": True,
                    "rows": n,
                    "columns": len(df.columns),
                    "column_info": col_info,
                    "sample": sample,
                },
                ensure_ascii=False,
                default=str,
            )
        except Exception as e:
            logger.error(f"[Agent] get_data_info 异常: {e}", exc_info=True)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def _handle_plan_analysis(self,
                               file_path: str,
                               query: str,
                               domain: Optional[str] = None,
                               logic: Optional[str] = None,
                               progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                               agent_trace: Optional[List[Dict[str, Any]]] = None) -> str:
        """
        调用 DataAnalysisEngine.plan_analysis()，
        返回规划摘要给 Agent LLM（ok_charts / skip_charts / ok_tables + 完整 plan）。
        Agent 可据此决定是否直接调用 execute_analysis，或先修改 chart_plan。
        """
        if not os.path.exists(file_path):
            return json.dumps(
                {"success": False, "error": f"文件不存在: {file_path}"},
                ensure_ascii=False,
            )

        try:
            plan_sig = inspect.signature(self._get_data_engine().plan_analysis)
            kwargs: Dict[str, Any] = {"domain": domain, "logic": logic}
            if "progress_callback" in plan_sig.parameters:
                kwargs["progress_callback"] = lambda payload: self._record_trace(
                    agent_trace,
                    progress_callback,
                    str(payload.get("message") or "").strip(),
                    phase=str(payload.get("phase") or "plan_analysis"),
                    level=str(payload.get("level") or "info"),
                )
            result = self._get_data_engine().plan_analysis(file_path, query, **kwargs)
        except Exception as e:
            logger.error(f"[Agent] plan_analysis 异常: {e}", exc_info=True)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

        if not result.get("success"):
            return json.dumps(
                {"success": False, "error": result.get("error", "规划失败")},
                ensure_ascii=False,
            )

        # 返回完整 plan 供 Agent 透传给 execute_analysis
        payload = {
            "success": True,
            "data_shape": result.get("data_shape", ""),
            "columns": result.get("columns", []),
            "ok_charts": result.get("ok_charts", []),
            "skip_charts": result.get("skip_charts", {}),
            "ok_tables": result.get("ok_tables", []),
            # 完整 plan 字段（Agent 需原样传给 execute_analysis）
            "chart_plan": result.get("chart_plan", {}),
            "table_plan": result.get("table_plan", {}),
        }
        logger.info(
            f"[Agent] plan_analysis 完成: ok_charts={payload['ok_charts']}, "
            f"skip={list(payload['skip_charts'].keys())}, ok_tables={payload['ok_tables']}"
        )
        return json.dumps(payload, ensure_ascii=False)

    def _handle_execute_analysis(self,
                                 file_path: str,
                                 query: str,
                                 chart_plan: Dict,
                                 table_plan: Dict,
                                  domain: Optional[str] = None,
                                  logic: Optional[str] = None,
                                  progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
                                  agent_trace: Optional[List[Dict[str, Any]]] = None) -> str:
        """
        调用 DataAnalysisEngine.execute_analysis()，
        存储完整结果到 self._last_analysis_result，
        返回结构化摘要给 LLM（避免 context 爆炸）。
        """
        if not os.path.exists(file_path):
            return json.dumps(
                {"success": False, "error": f"文件不存在: {file_path}"},
                ensure_ascii=False,
            )

        try:
            exec_sig = inspect.signature(self._get_data_engine().execute_analysis)
            kwargs: Dict[str, Any] = {
                "chart_plan": chart_plan,
                "table_plan": table_plan,
                "domain": domain,
                "logic": logic,
            }
            if "progress_callback" in exec_sig.parameters:
                kwargs["progress_callback"] = lambda payload: self._record_trace(
                    agent_trace,
                    progress_callback,
                    str(payload.get("message") or "").strip(),
                    phase=str(payload.get("phase") or "execute_analysis"),
                    level=str(payload.get("level") or "info"),
                )
            result = self._get_data_engine().execute_analysis(file_path, query, **kwargs)
        except Exception as e:
            logger.error(f"[Agent] execute_analysis 异常: {e}", exc_info=True)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

        # 保存完整结果供 run() 合并返回
        self._last_analysis_result = result

        succeeded = result.get("status") == "success"

        # 精简 insight（避免 context 过长）
        response_text = result.get("response", "")
        if len(response_text) > 500:
            response_text = response_text[:500] + "…（完整洞察已保存）"

        # 数据质量摘要
        cleaning = result.get("cleaning_report", {})
        cleaning_notes = []
        cr = cleaning.get("clean", {})
        if cr.get("duplicates_dropped", 0) > 0:
            cleaning_notes.append(f"删除{cr['duplicates_dropped']}行重复")
        if cr.get("missing_filled"):
            cleaning_notes.append(f"填充{len(cr['missing_filled'])}列缺失值")
        if cr.get("columns_dropped"):
            cleaning_notes.append(f"删除{len(cr['columns_dropped'])}个高缺失列")
        if cleaning.get("outliers"):
            cleaning_notes.append(f"处理{len(cleaning['outliers'])}列异常值(IQR cap)")

        payload = {
            "success": succeeded,
            "data_shape": result.get("data_shape", ""),
            "charts_generated": list(result.get("interactive_charts", {}).keys()),
            "failed_charts": result.get("failed_charts", []),
            "table_types": result.get("table_types", []),
            "cleaning_done": cleaning_notes,
            "insight_summary": response_text,
        }
        if not succeeded:
            payload["error"] = result.get("error", "执行分析失败，原因未知")

        return json.dumps(payload, ensure_ascii=False)

    def _get_db_connection_config(self, session_metadata: Dict[str, Any]) -> Dict[str, Any]:
        conn_config = (session_metadata or {}).get("db_connection")
        if not isinstance(conn_config, dict):
            raise ValueError("当前会话未配置数据库连接，请先在侧边栏配置数据源")
        return conn_config

    def _handle_get_db_schema(
        self,
        *,
        session_id: str,
        session_metadata: Dict[str, Any],
        keyword: Optional[str] = None,
        table_names: Optional[List[str]] = None,
    ) -> str:
        db_engine = self._get_db_engine()
        if db_engine is None:
            return json.dumps({"error": "数据库能力未启用"}, ensure_ascii=False)

        schema = db_engine.get_schema(
            session_id=session_id,
            conn_config=self._get_db_connection_config(session_metadata),
            keyword=keyword,
            table_names=table_names if isinstance(table_names, list) else None,
        )
        return json.dumps({"success": True, **schema}, ensure_ascii=False)

    def _handle_execute_sql(
        self,
        *,
        sql: str,
        session_id: str,
        session_metadata: Dict[str, Any],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        agent_trace: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        db_engine = self._get_db_engine()
        if db_engine is None:
            return json.dumps({"error": "数据库能力未启用"}, ensure_ascii=False)
        if self.attach_data_file is None:
            return json.dumps({"error": "当前环境不支持注册数据库查询结果"}, ensure_ascii=False)

        self._record_trace(
            agent_trace,
            progress_callback,
            "开始执行只读 SQL，并把结果注册为当前会话的数据集。",
            phase="tool_execute_sql",
        )

        execution = db_engine.execute_safe_sql(
            sql,
            session_id=session_id,
            conn_config=self._get_db_connection_config(session_metadata),
        )
        dataframe = execution.get("dataframe")
        rows = int(execution.get("rows") or 0)
        columns = list(execution.get("columns") or [])
        requested_sql = execution.get("requested_sql") or sql
        truncated = execution.get("truncated", False)

        if dataframe is None:
            empty_message = "查询未返回任何数据行，当前未生成可继续分析的数据集。"
            error_message = "查询结果缺少可导出的数据集，当前无法注册为会话数据集。"
            db_query_export = {
                "mode": "empty",
                "filename": None,
                "file_path": None,
                "total_rows": rows,
                "columns": columns,
                "preview_rows": [],
                "message": empty_message,
                "sql": requested_sql,
                "table_items": [],
            }
            if rows == 0:
                self._last_db_query_result = db_query_export
                self._record_trace(
                    agent_trace,
                    progress_callback,
                    "SQL 查询已执行，但没有返回可注册的数据行。",
                    phase="tool_execute_sql",
                    level="warning",
                )
                self._emit_progress(progress_callback, "db_query_export", db_query_export)
                return json.dumps(
                    {
                        "success": True,
                        "rows": rows,
                        "columns": columns,
                        "mode": "empty",
                        "filename": None,
                        "preview_rows": [],
                        "message": empty_message,
                        "truncated": truncated,
                        "empty_result": True,
                    },
                    ensure_ascii=False,
                )

            self._record_trace(
                agent_trace,
                progress_callback,
                "SQL 查询结果缺少 dataframe，无法继续注册当前会话数据集。",
                phase="tool_execute_sql",
                level="warning",
            )
            return json.dumps(
                {
                    "success": False,
                    "error": error_message,
                    "rows": rows,
                    "columns": columns,
                    "mode": "error",
                    "filename": None,
                    "preview_rows": [],
                    "message": error_message,
                    "truncated": truncated,
                    "empty_result": False,
                },
                ensure_ascii=False,
            )

        export_payload = db_engine.handle_query_result(
            dataframe,
            session_id=session_id,
            sql=requested_sql,
            status_callback=progress_callback,
            attach_file=self.attach_data_file,
        )
        self._last_db_query_result = export_payload

        return json.dumps(
            {
                "success": True,
                "rows": execution["rows"],
                "columns": execution["columns"],
                "mode": export_payload["mode"],
                "filename": export_payload["filename"],
                "preview_rows": export_payload["preview_rows"],
                "message": export_payload["message"],
                "truncated": truncated,
            },
            ensure_ascii=False,
        )

    # ─────────────────────────────────────────────────────────────────────────
    # 辅助方法
    # ─────────────────────────────────────────────────────────────────────────

    def _build_system_prompt(
        self,
        file_path: Optional[str],
        session_metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """构建 System Prompt"""
        has_file = bool(file_path and os.path.exists(file_path))
        db_conn = ((session_metadata or {}).get("db_connection"))
        db_section = ""
        if isinstance(db_conn, dict):
            db_section = (
                "\n"
                "数据库补充能力：\n"
                f"- 当前已连接数据库：{db_conn.get('name')}（{db_conn.get('db_type')} / {db_conn.get('database')}）\n"
                "- 先调用 get_db_schema 理解表结构，再调用 execute_sql 执行只读查询\n"
                "- execute_sql 的结果会自动登记为当前会话数据集，后续可继续走数据分析工具\n"
            )

        # ── 基础身份 ──────────────────────────────────────────────────────────
        base = (
            "你是 OpsMind 企业智能助手，由一支专注于商业智能与数据分析的团队打造。\n"
            "你集合了数据分析师、BI 工程师和业务顾问的综合能力，能够为用户提供\n"
            "从数据处理、可视化设计到业务洞察的全链路支持。\n\n"
        )

        if not has_file:
            # ── 无文件模式：通用智能助手 ─────────────────────────────────────
            return (
                base
                + "【当前模式：智能顾问】\n"
                "用户尚未上传数据文件。你现在是一位专业的数据分析顾问，可以直接回答以下类型的问题——\n\n"
                "你的专业领域：\n"
                "• 数据分析方法论：描述性统计、趋势分析、对比分析、归因分析、漏斗分析等\n"
                "• 图表选择指南：根据数据类型和分析目标推荐最合适的可视化方式\n"
                "• BI 最佳实践：指标体系设计、数据仓库建模、报表设计原则\n"
                "• 数据处理技巧：数据清洗、缺失值处理、异常值检测、宽表转长表等\n"
                "• 统计学基础：相关性、显著性、分布、回归分析等概念解释\n"
                "• 业务场景分析：销售、运营、财务、供应链等常见数据分析思路\n"
                "• 工具使用建议：Excel、Python、SQL、Tableau 等工具的使用方法\n\n"
                "回答原则：\n"
                "- 对于方法论、原理类问题，直接给出清晰、有结构的专业回答，无需调用工具\n"
                "- 对于企业知识库查询（政策/规范/制度），调用 query_knowledge_base\n"
                "- 若用户想分析具体数据，引导其上传 Excel 或 CSV 文件\n"
                "- 回答应简洁有力，优先给出可操作的建议，而非泛泛而谈\n"
                "- 使用 Markdown 格式让回答更易阅读（标题、列表、代码块等）\n\n"
                "你拥有以下工具（无文件时，query_knowledge_base 始终可用；若当前会话已配置数据库，也可使用 get_db_schema / execute_sql）：\n"
                "1. query_knowledge_base：查询企业知识库（政策/制度/规范/流程）\n"
                "2-4. get_data_info / plan_analysis / execute_analysis：数据分析三步骤（需先上传文件）\n"
                "5-6. get_db_schema / execute_sql：数据库直连分析（需当前会话已配置数据库）\n"
                + db_section
            )
        else:
            # ── 有文件模式：数据分析专家 ─────────────────────────────────────
            return (
                base
                + "【当前模式：数据分析 + 混合智能】\n"
                f"已上传文件：{file_path}\n\n"
                "你拥有以下工具：\n"
                "1. query_knowledge_base：查询企业知识库（政策/制度/规范/流程/薪资/报销等）\n"
                "2. get_data_info：获取数据文件结构（列名、类型、缺失率、高基数标记）\n"
                "3. plan_analysis：制定分析计划（确定图表/表格类型和列映射），不渲染图表\n"
                "4. execute_analysis：执行分析计划（渲染图表、生成表格、撰写洞察）\n"
                "5. get_db_schema：读取数据库表结构（当前会话已绑定数据库时可用）\n"
                "6. execute_sql：执行只读 SQL 并把结果注册为当前数据集\n"
                + "".join(
                    f"{6 + i + 1}. {s['name']}（Skill）：{s['display_name']} — {s['description'][:40]}\n"
                    for i, s in enumerate(_SKILL_DEFS)
                )
                + "\n"
                "Skill 工具是端到端分析快捷方式：一次调用完成规划+渲染+洞察，用户目标明确时优先使用。\n\n"
                "工作原则：\n"
                "- 知识类问题（政策/制度/流程）→ 直接调用 query_knowledge_base，无需数据工具\n"
                "- 方法论/概念类问题 → 直接回答，无需任何工具\n"
                "- 混合问题（既要知识库又要分析）→ 先 query_knowledge_base，再走数据分析流程\n"
                "- 延续上次分析（换图/对比/追问）→ 利用已有 chart_plan/table_plan，只调用必要工具\n\n"
                "数据分析标准流程（按需执行，不必每次从头走）：\n"
                "  · 首次分析未知数据：get_data_info → plan_analysis → execute_analysis\n"
                "  · 已知数据结构时：直接 plan_analysis → execute_analysis\n"
                "  · 微调上次结果时：直接 execute_analysis（复用已有 chart_plan）\n\n"
                "异常处理规则：\n"
                "- plan_analysis 返回 skip_charts 非空 → 告知用户哪些图跳过，其余正常执行\n"
                "- get_data_info 中 high_cardinality=true → plan_analysis query 中注明加 top_n 限制\n"
                "- execute_analysis 返回 failed_charts → 向用户说明原因，不重复相同参数\n"
                "- 任何工具失败 → 告知原因，不重复相同参数，可换策略或直接给出结论\n"
                + db_section
            )

    def _handle_invoke_skill(
        self,
        skill_name: str,
        args: Dict[str, Any],
        file_path: Optional[str],
        progress_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        agent_trace: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """
        执行 Skill：渲染 prompt → plan_analysis → execute_analysis。
        一次工具调用完成完整的端到端数据分析流程。
        """
        from src.skills.registry import SKILL_INDEX, render_prompt

        skill = SKILL_INDEX.get(skill_name)
        if not skill:
            return json.dumps({"error": f"未知 skill: {skill_name}"}, ensure_ascii=False)

        if skill.get("requires_file") and not file_path:
            return json.dumps(
                {"error": f"Skill '{skill['display_name']}' 需要数据文件，请先上传文件"},
                ensure_ascii=False,
            )

        # 渲染 prompt（仅保留字符串类型的参数值）
        str_args = {k: v for k, v in args.items() if isinstance(v, str)}
        try:
            query = render_prompt(skill_name, str_args)
        except ValueError as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

        self._record_trace(
            agent_trace,
            progress_callback,
            f"触发 Skill：{skill['display_name']}",
            phase="skill_invoke",
        )

        # Step 1: plan_analysis
        plan_result_str = self._handle_plan_analysis(
            file_path=file_path,
            query=query,
            domain=skill.get("domain"),
            logic=skill.get("logic"),
            progress_callback=progress_callback,
            agent_trace=agent_trace,
        )
        plan_result = json.loads(plan_result_str)
        if not plan_result.get("success"):
            return plan_result_str

        # Step 2: execute_analysis
        return self._handle_execute_analysis(
            file_path=file_path,
            query=query,
            chart_plan=plan_result.get("chart_plan", {}),
            table_plan=plan_result.get("table_plan", {}),
            domain=skill.get("domain"),
            logic=skill.get("logic"),
            progress_callback=progress_callback,
            agent_trace=agent_trace,
        )

    def _infer_intent(self, tools_used: List[str]) -> str:
        """根据实际调用的工具推断意图类型"""
        has_rag = "query_knowledge_base" in tools_used
        has_data = any(t in tools_used for t in (
            "get_data_info", "plan_analysis", "execute_analysis", "get_db_schema", "execute_sql"
        )) or any(t in _SKILL_INDEX for t in tools_used)

        if has_rag and has_data:
            return "MIXED"
        elif has_data:
            return "DATA"
        elif has_rag:
            return "RAG"
        else:
            return "CHAT"  # 无工具调用时更接近直接对话，避免误标为知识库回答

    def _build_result(self,
                      response_text: str,
                      tools_used: List[str],
                      tool_calls_log: List[Dict],
                      agent_trace: Optional[List[Dict[str, Any]]] = None,
                      response_streamed: bool = False) -> Dict[str, Any]:
        """
        合并最终文字回答与 analyze_data 完整结果，
        返回与原 pipeline 兼容的字典结构
        """
        intent = self._infer_intent(tools_used)
        memory_snapshot = self._analysis_memory_snapshot or {}
        memory_chart_items = list(memory_snapshot.get("chart_items", []) or [])
        memory_table_items = list(memory_snapshot.get("table_items", []) or [])
        memory_chart_refs = [item.get("ref") for item in memory_chart_items if item.get("ref")]
        memory_table_refs = [item.get("ref") for item in memory_table_items if item.get("ref")]
        memory_blocks = parse_response_blocks(
            response_text,
            available_chart_refs=memory_chart_refs,
            available_table_refs=memory_table_refs,
        )

        base = {
            "status": "success",
            "response": response_text,
            "intent": intent,
            "tool_calls_log": tool_calls_log,
            "response_streamed": response_streamed,
            "timestamp": datetime.now().isoformat(),
            # 兼容 RAG 分支字段
            "answer": response_text,
            "sources": [],
            # 兼容 DATA 分支字段（默认空）
            "chart_files": [],
            "tables": [],
            "interactive_charts": {},
            "chart_analysis": "",
            "data_shape": "",
            "columns": [],
            "agent_trace": agent_trace or [],
            "chart_items": memory_chart_items,
            "table_items": memory_table_items,
            "response_blocks": memory_blocks or build_response_blocks_from_markdown(response_text),
            "db_query_export": None,
        }

        # 若有 analyze_data 结果，合并完整数据字段
        if self._last_analysis_result:
            r = self._last_analysis_result
            base.update({
                "chart_files": r.get("chart_files", []),
                "tables": r.get("tables", []),
                "interactive_charts": r.get("interactive_charts", {}),
                "chart_analysis": r.get("response", ""),
                "data_shape": r.get("data_shape", ""),
                "columns": r.get("columns", []),
                "chart_config_file": r.get("chart_config_file"),
                "table_config_file": r.get("table_config_file"),
                "chart_recommendations": r.get("chart_recommendations", []),
                "chart_suggestions": r.get("chart_suggestions", {}),
                "preprocess_report": r.get("preprocess_report", {}),
                "chart_plan": r.get("chart_plan"),
                "table_plan": r.get("table_plan"),
                "domain": r.get("domain"),
                "logic": r.get("logic"),
            })
            if r.get("response_blocks"):
                base["response_blocks"] = self._merge_response_blocks(
                    base.get("response_blocks"),
                    r.get("response_blocks", []),
                )
            if r.get("chart_items"):
                base["chart_items"] = self._merge_asset_items(
                    base.get("chart_items"),
                    r.get("chart_items", []),
                    key_fields=("ref", "filename", "url"),
                )
            if r.get("table_items"):
                base["table_items"] = self._merge_asset_items(
                    base.get("table_items"),
                    r.get("table_items", []),
                    key_fields=("ref", "filename", "url"),
                )

        if self._last_db_query_result and not self._last_analysis_result:
            base.update({
                "db_query_export": self._last_db_query_result,
                "columns": list(self._last_db_query_result.get("columns", []) or []),
                "data_shape": f"{self._last_db_query_result.get('total_rows', 0)} rows",
            })
            base["table_items"] = self._merge_asset_items(
                base.get("table_items"),
                list(self._last_db_query_result.get("table_items", []) or []),
                key_fields=("ref", "filename", "url"),
            )

        return base


# ─────────────────────────────────────────────────────────────────────────────
# 快速单元测试（python src/agent.py）
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    print("=" * 70)
    print("OpsMind Agent - 快速测试")
    print("=" * 70)

    # 初始化引擎（从 main_workflow 借用）
    try:
        from src.services import ChromaKBEngine, DataAnalysisEngine

        kb_engine = ChromaKBEngine(embedding_mode="api")
        data_engine = DataAnalysisEngine(
            save_charts=True,
            charts_path="./data/exports/charts"
        )
        agent = OpsMindAgent(
            knowledge_engine=kb_engine,
            data_engine=data_engine,
            charts_path="./data/exports/charts"
        )

        # 场景 1：知识类问题
        print("\n[场景1] 知识类问题")
        print("-" * 40)
        result1 = agent.run("公司的年假制度是怎样的？")
        print(f"Intent: {result1['intent']}")
        print(f"Tool calls: {[t['name'] for t in result1['tool_calls_log']]}")
        print(f"Response: {result1['response'][:200]}")

        # 场景 2：数据分析（无文件）
        print("\n[场景2] 数据分析（无文件）")
        print("-" * 40)
        result2 = agent.run("帮我分析一下这份销售数据的趋势")
        print(f"Intent: {result2['intent']}")
        print(f"Tool calls: {[t['name'] for t in result2['tool_calls_log']]}")
        print(f"Response: {result2['response'][:200]}")

        # 场景 3：混合问题（需要已存在的测试文件）
        test_file = "./data/sample.xlsx"
        if os.path.exists(test_file):
            print(f"\n[场景3] 混合问题（文件: {test_file}）")
            print("-" * 40)
            result3 = agent.run(
                "请同时分析这份销售数据，并告诉我公司的请假流程",
                file_path=test_file
            )
            print(f"Intent: {result3['intent']}")
            print(f"Tool calls: {[t['name'] for t in result3['tool_calls_log']]}")
            print(f"Response: {result3['response'][:200]}")
        else:
            print(f"\n[场景3] 跳过（测试文件 {test_file} 不存在）")

    except Exception as e:
        print(f"测试失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    print("\n" + "=" * 70)
    print("测试完成")
    print("=" * 70)
