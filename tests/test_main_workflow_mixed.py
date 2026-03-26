from typing import Any, Dict, List

import src.main_workflow as main_workflow


class FakeKBEngine:
    def __init__(self, answer: str = "报销金额超过 5000 元需总监审批"):
        self.answer = answer
        self.queries: List[str] = []

    def ask_knowledge_base(self, query: str) -> Dict[str, Any]:
        self.queries.append(query)
        return {
            "status": "success",
            "answer": self.answer,
            "sources": ["报销制度.md"],
        }


class FailingKBEngine(FakeKBEngine):
    def __init__(self, error: str = "知识库暂时不可用"):
        super().__init__(answer="")
        self.error = error

    def ask_knowledge_base(self, query: str) -> Dict[str, Any]:
        self.queries.append(query)
        return {
            "status": "error",
            "error": self.error,
            "answer": "",
            "sources": [],
        }


class FakeDataEngine:
    def __init__(self):
        self.table_configs: List[Dict[str, Any] | None] = []
        self.calls: List[Dict[str, Any]] = []

    def set_table_config(self, config):
        self.table_configs.append(config)

    def analyze(
        self,
        file_path: str,
        query: str,
        *,
        domain=None,
        logic=None,
        business_context=None,
    ):
        self.calls.append(
            {
                "file_path": file_path,
                "query": query,
                "domain": domain,
                "logic": logic,
                "business_context": business_context,
            }
        )
        return {
            "status": "success",
            "response": "发现 2 条报销记录超出免审批阈值。",
            "answer": "发现 2 条报销记录超出免审批阈值。",
            "chart_files": [],
            "tables": [],
            "interactive_charts": {},
            "data_shape": "10 行 × 6 列",
            "columns": ["部门", "金额"],
            "logic": logic,
            "domain": domain,
        }


class RecordingKBEngine(FakeKBEngine):
    def __init__(self, order: List[str], answer: str = "报销金额超过 5000 元需总监审批"):
        super().__init__(answer=answer)
        self.order = order

    def ask_knowledge_base(self, query: str) -> Dict[str, Any]:
        self.order.append("kb")
        return super().ask_knowledge_base(query)


class RecordingDataEngine(FakeDataEngine):
    def __init__(self, order: List[str]):
        super().__init__()
        self.order = order

    def analyze(
        self,
        file_path: str,
        query: str,
        *,
        domain=None,
        logic=None,
        business_context=None,
    ):
        self.order.append("data")
        return super().analyze(
            file_path,
            query,
            domain=domain,
            logic=logic,
            business_context=business_context,
        )


def test_process_query_runs_kb_then_data_for_mixed_request(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "expense.csv"
    data_file.write_text("部门,金额\n市场部,6800\n运营部,3200\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    fake_kb = FakeKBEngine()
    fake_data = FakeDataEngine()

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "FINANCE",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "kb_then_data",
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(core, "_ensure_data_engine", lambda: fake_data)
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("mixed query should bypass agent")),
    )

    events = []
    result = core.process_query(
        "按照报销制度检查这张报销表里有没有超标项",
        status_callback=lambda event, data: events.append((event, data)),
    )

    assert result["status"] == "success"
    assert result["intent"] == "MIXED"
    assert result["sources"] == ["报销制度.md"]
    assert "规则依据摘要" in result["response"]
    assert "数据分析结果" in result["response"]

    assert fake_kb.queries == ["按照报销制度检查这张报销表里有没有超标项"]
    assert len(fake_data.calls) == 1
    analyze_call = fake_data.calls[0]
    assert analyze_call["file_path"] == str(data_file)
    assert analyze_call["domain"] == "FINANCE"
    assert analyze_call["logic"] == "QUALITY"
    assert "总监审批" in (analyze_call["business_context"] or "")

    tool_names = [call["name"] for call in result["tool_calls_log"]]
    assert tool_names == ["query_knowledge_base", "analyze_data"]
    assert any(event == "tool" and data["name"] == "query_knowledge_base" for event, data in events)
    assert any(event == "tool" and data["name"] == "analyze_data" for event, data in events)


def test_process_query_returns_waiting_reply_for_mixed_request_without_file(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    fake_kb = FakeKBEngine(answer="请假超过 3 天需要部门负责人审批。")

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "HR",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "kb_then_data",
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("mixed waiting branch should bypass agent")),
    )

    result = core.process_query("按照请假制度核查这份考勤表有没有异常")

    assert result["status"] == "waiting"
    assert result["intent"] == "MIXED"
    assert result["accepted_formats"] == [".xlsx", ".xls", ".csv"]
    assert "请假超过 3 天需要部门负责人审批" in result["response"]
    assert "请上传 Excel 或 CSV 文件" in result["response"]

    messages = core.context_manager.get_messages(core.current_session_id)
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[-1]["intent"] == "MIXED"


def test_process_query_runs_data_then_kb_for_mixed_request(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "attendance.csv"
    data_file.write_text("员工,迟到分钟\n张三,18\n李四,3\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    order: List[str] = []
    fake_kb = RecordingKBEngine(order, answer="制度规定：迟到超过 15 分钟记严重迟到并处罚款。")
    fake_data = RecordingDataEngine(order)

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "HR",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "data_then_kb",
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(core, "_ensure_data_engine", lambda: fake_data)
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("mixed query should bypass agent")),
    )

    result = core.process_query("先分析这份考勤表里的异常，再判断是否符合请假制度")

    assert result["status"] == "success"
    assert result["intent"] == "MIXED"
    assert order == ["data", "kb"]
    assert "数据分析结果" in result["response"]
    assert "相关制度/口径依据" in result["response"]
    assert "发现 2 条报销记录超出免审批阈值" in fake_kb.queries[0]

    tool_names = [call["name"] for call in result["tool_calls_log"]]
    assert tool_names == ["analyze_data", "query_knowledge_base"]


def test_process_query_falls_back_to_data_result_when_kb_fails_first(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "expense.csv"
    data_file.write_text("部门,金额\n市场部,6800\n运营部,3200\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    fake_kb = FailingKBEngine(error="知识库暂时不可用")
    fake_data = FakeDataEngine()

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "FINANCE",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "kb_then_data",
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(core, "_ensure_data_engine", lambda: fake_data)

    result = core.process_query("按照制度检查这张报销表是否异常")

    assert result["status"] == "success"
    assert result["intent"] == "MIXED"
    assert "数据分析结果" in result["response"]
    assert "知识库暂时不可用" in result["response"]
    tool_names = [call["name"] for call in result["tool_calls_log"]]
    assert tool_names == ["query_knowledge_base", "analyze_data"]


def test_process_query_waits_for_file_before_kb_lookup_in_data_then_kb_mode(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    fake_kb = FakeKBEngine(answer="请假超过 3 天需要部门负责人审批。")

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "HR",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "data_then_kb",
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("mixed waiting branch should bypass agent")),
    )

    result = core.process_query("先分析这份考勤表里的异常，再判断是否符合请假制度")

    assert result["status"] == "waiting"
    assert result["intent"] == "MIXED"
    assert result["accepted_formats"] == [".xlsx", ".xls", ".csv"]
    assert "先做数据分析再核对制度/业务口径" in result["response"]
    assert fake_kb.queries == []


def test_process_query_routes_agent_decides_mixed_request_to_agent(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "expense.csv"
    data_file.write_text("部门,金额\n市场部,6800\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    agent_calls: List[Dict[str, Any]] = []

    class _FakeAgent:
        def run(self, query, file_path=None, session_messages=None, progress_callback=None):
            agent_calls.append({"query": query, "file_path": file_path})
            return {
                "status": "success",
                "intent": "MIXED",
                "response": "我决定先查规则再继续分析。",
                "answer": "我决定先查规则再继续分析。",
                "tool_calls_log": [],
                "chart_files": [],
                "interactive_charts": {},
                "tables": [],
            }

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "FINANCE",
                "logic": "QUALITY",
                "needs_kb": True,
                "needs_data": True,
                "mix_mode": "agent_decides",
                "confidence": 0.82,
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_agent", lambda: _FakeAgent())
    monkeypatch.setattr(
        core,
        "_handle_mixed_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("agent_decides should not force explicit mixed path")),
    )

    result = core.process_query("结合规则和数据一起判断这份报销表是否异常")

    assert result["status"] == "success"
    assert result["intent"] == "MIXED"
    assert len(agent_calls) == 1
    assert agent_calls[0]["file_path"] == str(data_file)


def test_process_query_persists_analysis_plan_metadata_for_follow_up(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "sales.csv"
    data_file.write_text("月份,销售额\n1月,100\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    class _FakeAgent:
        def run(self, query, file_path=None, session_messages=None, progress_callback=None):
            return {
                "status": "success",
                "intent": "DATA",
                "query": query,
                "response": "已完成趋势分析。",
                "answer": "已完成趋势分析。",
                "tool_calls_log": [],
                "chart_files": [],
                "interactive_charts": {},
                "tables": [],
                "chart_plan": {
                    "chart_types": ["bar"],
                    "column_mappings": {"bar": {"x": "月份", "y": "销售额"}},
                },
                "table_plan": {"table_types": ["basic_stats"], "column_mappings": {}},
                "data_shape": "12 行 × 2 列",
                "columns": ["月份", "销售额"],
                "logic": "TREND",
                "domain": "FINANCE",
            }

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "FINANCE",
                "logic": "TREND",
                "needs_kb": False,
                "needs_data": True,
                "mix_mode": None,
                "confidence": 0.9,
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_agent", lambda: _FakeAgent())

    result = core.process_query("分析销售趋势")

    assert result["status"] == "success"
    messages = core.context_manager.get_messages(core.current_session_id)
    metadata = messages[-1]["metadata"]
    assert metadata["analysis_query"] == "分析销售趋势"
    assert metadata["chart_plan"]["chart_types"] == ["bar"]
    assert metadata["table_plan"]["table_types"] == ["basic_stats"]
    assert metadata["columns"] == ["月份", "销售额"]
