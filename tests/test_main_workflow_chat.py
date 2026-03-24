from typing import Any, Dict, List, Optional

import src.main_workflow as main_workflow
from src.router import IntentResult


class FakeChatEngine:
    def chat(
        self,
        query: str,
        session_messages: Optional[List[Dict[str, Any]]] = None,
        status_callback=None,
        has_file: bool = False,
    ) -> Dict[str, Any]:
        if status_callback:
            status_callback("intent", {"primary": "CHAT", "logic": None, "domain": None})
            status_callback("status", {"message": "我在想想怎么回答更贴切..."})
            status_callback("token", {"content": "你好呀"})
        return {
            "status": "success",
            "intent": "CHAT",
            "response": "你好呀",
            "answer": "你好呀",
            "tool_calls_log": [],
            "sources": [],
            "response_streamed": True,
            "logic": None,
            "domain": None,
        }


def test_process_query_bypasses_agent_for_chat(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))

    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", domain=None, logic=None),
    )
    monkeypatch.setattr(core, "_ensure_chat_engine", lambda: FakeChatEngine())

    def fail_agent():
        raise AssertionError("chat queries should bypass the heavy agent path")

    monkeypatch.setattr(core, "_ensure_agent", fail_agent)

    events = []
    result = core.process_query("你好", status_callback=lambda event, data: events.append((event, data)))

    assert result["status"] == "success"
    assert result["intent"] == "CHAT"
    assert result["response"] == "你好呀"
    assert any(event == "token" for event, _ in events)

    messages = core.context_manager.get_messages(core.current_session_id)
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert messages[-1]["intent"] == "CHAT"


def test_low_confidence_chat_with_file_and_data_signal_demotes_to_agent(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("月份,销售额\n1月,100\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    agent_calls = []

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.CHAT,
            {
                "primary": "CHAT",
                "domain": None,
                "logic": None,
                "needs_kb": False,
                "needs_data": False,
                "mix_mode": None,
                "confidence": 0.5,
            },
        ),
    )
    monkeypatch.setattr(
        core,
        "_handle_chat_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("low-confidence chat should be demoted to data/agent path")),
    )

    class _FakeAgent:
        def run(self, query, file_path=None, session_messages=None, progress_callback=None):
            agent_calls.append({"query": query, "file_path": file_path})
            return {
                "status": "success",
                "intent": "DATA",
                "response": "已进入数据分析流程。",
                "answer": "已进入数据分析流程。",
                "tool_calls_log": [],
                "chart_files": [],
                "interactive_charts": {},
                "tables": [],
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_agent", lambda: _FakeAgent())

    result = core.process_query("分析这份报表的趋势")

    assert result["status"] == "success"
    assert result["intent"] == "DATA"
    assert len(agent_calls) == 1
    assert agent_calls[0]["file_path"] == str(data_file)
