"""
OpsMind ReAct Agent
通过 Tool Calling 实现动态决策的智能助手
替代固定 Pipeline 架构，让 LLM 自主选择分析路径
"""

import os
import sys
import json
import logging
from typing import Dict, List, Optional, Any
from datetime import datetime

from openai import OpenAI
from dotenv import load_dotenv

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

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
            "name": "analyze_data",
            "description": (
                "对数据文件执行完整的智能数据分析，包括统计洞察、图表生成、表格生成。"
                "建议先调用 get_data_info 了解数据结构，再调用此工具。"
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
                            "业务领域（可选）。可选值：SALES（销售）、HR（人力资源）、"
                            "FINANCE（财务）、OPERATIONS（运营）、QUALITY（质量）、GENERAL（通用）"
                        )
                    },
                    "logic": {
                        "type": "string",
                        "description": (
                            "分析逻辑模式（可选）。可选值：ACHIEVING（达成进度）、"
                            "COMPOSITION（结构占比）、FLOW（流转损耗）、DISTRIBUTION（分布集中）、"
                            "TREND（趋势变化）、CORRELATION（关联对比）、COMPARISON（排名对比）、"
                            "GEOSPATIAL（地理分布）、QUALITY（质量控制）、PROCESS（流程进度）"
                        )
                    }
                },
                "required": ["file_path", "query"]
            }
        }
    }
]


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
                 knowledge_engine,
                 data_engine,
                 charts_path: str = "./data/exports/charts",
                 max_iterations: int = 6):
        """
        初始化 Agent

        Args:
            knowledge_engine: MaxKBEngine 实例
            data_engine: DataAnalysisEngine 实例
            charts_path: 图表保存路径
            max_iterations: ReAct 最大迭代轮数
        """
        self.knowledge_engine = knowledge_engine
        self.data_engine = data_engine
        self.charts_path = charts_path
        self.max_iterations = max_iterations

        self.client = OpenAI(
            api_key=os.getenv("DEEPSEEK_API_KEY"),
            base_url=os.getenv("DEEPSEEK_API_BASE")
        )

        # 存储最近一次 analyze_data 完整结果，供 run() 合并到返回值
        self._last_analysis_result: Optional[Dict] = None

        logger.info("OpsMindAgent 初始化完成")

    # ─────────────────────────────────────────────────────────────────────────
    # 公开入口
    # ─────────────────────────────────────────────────────────────────────────

    def run(self,
            query: str,
            file_path: Optional[str] = None,
            session_messages: Optional[List[Dict]] = None) -> Dict[str, Any]:
        """
        执行 ReAct 循环，返回最终结果

        Args:
            query: 用户当前问题
            file_path: 已上传文件路径（可为 None）
            session_messages: 会话历史（最近 10 条）

        Returns:
            与原 pipeline 兼容的结果字典
        """
        self._last_analysis_result = None
        tool_calls_log: List[Dict] = []
        tools_used: List[str] = []
        # 方案 A：重复调用指纹集合，key = (tool_name, sorted_args_json)
        call_fingerprints: set = set()

        # ── 构建初始 messages ────────────────────────────────────────────────
        system_prompt = self._build_system_prompt(file_path)
        # 只保留 role/content 字段，去除数据库附加字段（id, session_id, metadata 等）
        raw_history = (session_messages or [])[-10:]
        history = [
            {"role": m["role"], "content": m.get("content") or ""}
            for m in raw_history
            if m.get("role") in ("user", "assistant", "system") and m.get("content")
        ]

        messages: List[Dict] = [
            {"role": "system", "content": system_prompt},
            *history,
            {"role": "user", "content": query}
        ]

        # ── ReAct 循环 ───────────────────────────────────────────────────────
        for iteration in range(self.max_iterations):
            logger.info(f"[Agent] 第 {iteration + 1} 轮 LLM 调用")

            response = self.client.chat.completions.create(
                model="deepseek-chat",
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                temperature=0.2,
                max_tokens=2000
            )

            msg = response.choices[0].message

            # 无工具调用 → 终止，使用当前回复作为最终答案
            if not msg.tool_calls:
                final_text = msg.content or ""
                logger.info(f"[Agent] 完成，无工具调用，直接回复")
                return self._build_result(
                    final_text, tools_used, tool_calls_log
                )

            # 追加 assistant 消息（含 tool_calls）
            messages.append({
                "role": "assistant",
                "content": msg.content,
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
            })

            # ── 执行所有工具调用 ─────────────────────────────────────────────
            for tc in msg.tool_calls:
                tool_name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}

                logger.info(f"[Agent] 调用工具: {tool_name}, 参数: {args}")

                # 方案 A：重复调用检测，相同 (工具名, 参数) 直接拦截，不实际执行
                fingerprint = (tool_name, json.dumps(args, sort_keys=True))
                if fingerprint in call_fingerprints:
                    logger.warning(f"[Agent] 重复调用拦截: {tool_name}，参数与上次完全相同，跳过执行")
                    tool_result = json.dumps(
                        {"error": "已重复调用相同参数，本次跳过。请换用不同参数或直接给出结论。"},
                        ensure_ascii=False
                    )
                else:
                    call_fingerprints.add(fingerprint)
                    tool_result = self._execute_tool(tool_name, args, file_path)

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

                # 追加 tool result 消息
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": tool_result
                })

        # 超过最大迭代次数，强制最后一次调用（不带工具）
        logger.warning(f"[Agent] 达到最大迭代次数 {self.max_iterations}，强制终止")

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
        messages.append({
            "role": "user",
            "content": (
                f"工具执行摘要如下：\n{summary_text}\n\n"
                "请基于成功的结果给出最终综合回答，对失败项向用户说明原因，不要重试任何工具。"
            )
        })

        final_response = self.client.chat.completions.create(
            model="deepseek-chat",
            messages=messages,
            temperature=0.2,
            max_tokens=2000
        )
        final_text = final_response.choices[0].message.content or ""

        return self._build_result(final_text, tools_used, tool_calls_log)

    # ─────────────────────────────────────────────────────────────────────────
    # 工具执行分发
    # ─────────────────────────────────────────────────────────────────────────

    def _execute_tool(self, name: str, args: Dict, file_path: Optional[str]) -> str:
        """
        分发工具调用，返回 JSON 字符串

        file_path 是会话级默认文件，工具参数中的 file_path 优先
        """
        try:
            if name == "query_knowledge_base":
                return self._handle_query_knowledge_base(args.get("query", ""))

            elif name == "get_data_info":
                fp = args.get("file_path") or file_path
                if not fp:
                    return json.dumps({"error": "未提供文件路径，请先上传数据文件"}, ensure_ascii=False)
                return self._handle_get_data_info(fp)

            elif name == "analyze_data":
                fp = args.get("file_path") or file_path
                if not fp:
                    return json.dumps({"error": "未提供文件路径，请先上传数据文件"}, ensure_ascii=False)
                return self._handle_analyze_data(
                    file_path=fp,
                    query=args.get("query", ""),
                    domain=args.get("domain"),
                    logic=args.get("logic")
                )

            else:
                return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)

        except Exception as e:
            logger.error(f"[Agent] 工具 {name} 执行异常: {e}", exc_info=True)
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    # ─────────────────────────────────────────────────────────────────────────
    # 工具处理器
    # ─────────────────────────────────────────────────────────────────────────

    def _handle_query_knowledge_base(self, query: str) -> str:
        """调用 MaxKBEngine 查询知识库，返回裁剪后的 JSON"""
        result = self.knowledge_engine.ask_knowledge_base(query)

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
            df = self.data_engine.load_data(file_path)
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

    def _handle_analyze_data(self,
                              file_path: str,
                              query: str,
                              domain: Optional[str] = None,
                              logic: Optional[str] = None) -> str:
        """
        调用 DataAnalysisEngine.analyze()，
        存储完整结果到 self._last_analysis_result，
        返回结构化摘要给 LLM（含 failed_charts、data_issues，避免 context 爆炸）。
        """
        if not os.path.exists(file_path):
            return json.dumps(
                {"success": False, "error": f"文件不存在: {file_path}"},
                ensure_ascii=False
            )

        try:
            result = self.data_engine.analyze(file_path, query, domain=domain, logic=logic)
        except Exception as e:
            logger.error(f"[Agent] analyze_data 异常: {e}", exc_info=True)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

        # 保存完整结果供 run() 合并
        self._last_analysis_result = result

        succeeded = result.get("status") == "success"

        # 精简 insight（避免 context 过长）
        response_text = result.get("response", "")
        if len(response_text) > 500:
            response_text = response_text[:500] + "…（完整洞察已保存）"

        # 提取数据质量摘要
        preprocess = result.get("preprocess_report", {})
        data_issues = preprocess.get("summary", "")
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
            "data_issues": data_issues,
            "cleaning_done": cleaning_notes,
            "insight_summary": response_text,
        }
        if not succeeded:
            payload["error"] = result.get("error", "分析失败，原因未知")

        return json.dumps(payload, ensure_ascii=False)

    # ─────────────────────────────────────────────────────────────────────────
    # 辅助方法
    # ─────────────────────────────────────────────────────────────────────────

    def _build_system_prompt(self, file_path: Optional[str]) -> str:
        """构建 System Prompt"""
        file_hint = ""
        if file_path and os.path.exists(file_path):
            file_hint = (
                f"\n\n【已上传文件】{file_path}\n"
                "建议先调用 get_data_info 了解数据结构，再调用 analyze_data 执行分析。"
            )

        return (
            "你是 OpsMind 企业智能助手，专注于企业数据分析与知识问答。\n\n"
            "你拥有以下工具：\n"
            "1. query_knowledge_base：查询企业知识库（政策/制度/规范/流程）\n"
            "2. get_data_info：获取数据文件结构信息（含列名、缺失率、唯一值数、高基数标记）\n"
            "3. analyze_data：对数据文件执行完整分析（图表+表格+洞察）\n\n"
            "工作原则：\n"
            "- 知识类问题 → 调用 query_knowledge_base\n"
            "- 数据分析问题 → 先调用 get_data_info 了解数据，再调用 analyze_data\n"
            "- 混合问题 → 可同时调用多种工具\n"
            "- 收到工具结果后，综合所有结果给出完整、专业的回答\n\n"
            "异常处理规则：\n"
            "- 若 analyze_data 返回 success=false，说明分析出错，需告知用户原因\n"
            "- 若 analyze_data 返回的 failed_charts 非空，说明部分图表因列映射失败未生成；\n"
            "  可再次调用 analyze_data，在 query 中注明'跳过 X 图，改用 Y 图'或'只要趋势图和表格'\n"
            "- 若 get_data_info 中某列 high_cardinality=true，在 analyze_data 的 query 中\n"
            "  提示'该列基数高，bar 图请加 top_n 限制'，避免图表渲染失败\n"
            "- 工具调用失败时，向用户说明失败原因，不要重复调用相同参数的工具"
            + file_hint
        )

    def _infer_intent(self, tools_used: List[str]) -> str:
        """根据实际调用的工具推断意图类型"""
        has_rag = "query_knowledge_base" in tools_used
        has_data = "analyze_data" in tools_used or "get_data_info" in tools_used

        if has_rag and has_data:
            return "MIXED"
        elif has_data:
            return "DATA"
        elif has_rag:
            return "RAG"
        else:
            return "RAG"  # 无工具调用，默认知识问答

    def _build_result(self,
                      response_text: str,
                      tools_used: List[str],
                      tool_calls_log: List[Dict]) -> Dict[str, Any]:
        """
        合并最终文字回答与 analyze_data 完整结果，
        返回与原 pipeline 兼容的字典结构
        """
        intent = self._infer_intent(tools_used)

        base = {
            "status": "success",
            "response": response_text,
            "intent": intent,
            "tool_calls_log": tool_calls_log,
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
                "domain": r.get("domain"),
                "logic": r.get("logic"),
            })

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
        from src.services import MaxKBEngine, DataAnalysisEngine

        kb_engine = MaxKBEngine()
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
