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
