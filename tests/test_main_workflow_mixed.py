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
