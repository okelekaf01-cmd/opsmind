from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock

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


class FakeKBEngine:
    def __init__(self):
        self.queries = []

    def ask_knowledge_base(self, query: str) -> Dict[str, Any]:
        self.queries.append(query)
        return {
            "status": "success",
            "answer": "公司的请假流程是：员工先提交申请，主管审批后生效。",
            "sources": ["员工请假制度.md"],
            "confidence": 0.93,
        }


def test_create_session_switches_current_session(tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    original_session_id = core.current_session_id

    new_session_id = core.create_session("新的对话")

    assert new_session_id != original_session_id
    assert core.current_session_id == new_session_id
    current_session = core.get_current_session()
    assert current_session.session_id == new_session_id
    assert current_session.title == "新的对话"


def test_get_workbench_settings_reads_user_preferences_once(tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    core.context_manager.db.get_user_preferences = MagicMock(
        return_value={"theme": "light"}
    )
    core.context_manager.db.get_app_settings = MagicMock(return_value={})

    settings = core.get_workbench_settings("user-1")

    assert settings["theme"] == "light"
    assert core.context_manager.db.get_user_preferences.call_count == 1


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


def test_process_query_persists_response_blocks_for_chat(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    expected_blocks = [
        {
            "type": "paragraph",
            "content": "你好呀",
        },
        {
            "type": "paragraph",
            "content": "如果你有文件，我也可以帮你分析。",
        },
    ]

    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", domain=None, logic=None),
    )

    class _BlockChatEngine:
        def chat(self, query, session_messages=None, status_callback=None, has_file=False):
            if status_callback:
                status_callback("intent", {"primary": "CHAT", "logic": None, "domain": None})
                status_callback("token", {"content": "你好呀"})
            return {
                "status": "success",
                "intent": "CHAT",
                "response": "你好呀",
                "answer": "你好呀",
                "response_blocks": expected_blocks,
                "tool_calls_log": [],
                "sources": [],
                "response_streamed": True,
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_chat_engine", lambda: _BlockChatEngine())
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("chat queries should not reach the agent path")),
    )

    result = core.process_query("你好")

    assert result["status"] == "success"
    assert result["response_blocks"] == expected_blocks

    messages = core.context_manager.get_messages(core.current_session_id)
    assert messages[-1]["metadata"]["response_blocks"] == expected_blocks


def test_process_query_chat_history_keeps_older_repeated_user_messages(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    repeated_query = "重复问题"
    captured_histories = []

    for role, content in [
        ("user", repeated_query),
        ("assistant", "第一次回答"),
        ("user", "中间问题"),
        ("assistant", "中间回答"),
        ("user", repeated_query),
        ("assistant", "第二次回答"),
    ]:
        core.context_manager.add_message(role=role, content=content, session_id=core.current_session_id)

    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", domain=None, logic=None),
    )

    class _HistoryCapturingChatEngine:
        def chat(self, query, session_messages=None, status_callback=None, has_file=False):
            captured_histories.append(list(session_messages or []))
            return {
                "status": "success",
                "intent": "CHAT",
                "response": "这次也回答你",
                "answer": "这次也回答你",
                "tool_calls_log": [],
                "sources": [],
                "response_streamed": True,
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_chat_engine", lambda: _HistoryCapturingChatEngine())
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("chat queries should not reach the agent path")),
    )

    result = core.process_query(repeated_query)

    assert result["status"] == "success"
    repeated_user_messages = [
        message
        for message in captured_histories[-1]
        if message["role"] == "user" and message["content"] == repeated_query
    ]
    assert len(repeated_user_messages) == 2
    assert captured_histories[-1][-1]["role"] == "assistant"
    assert captured_histories[-1][-1]["content"] == "第二次回答"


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


def test_process_query_agent_history_keeps_older_repeated_user_messages(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    repeated_query = "重复问题"
    agent_calls = []

    for role, content in [
        ("user", repeated_query),
        ("assistant", "第一次回答"),
        ("user", "补充问题"),
        ("assistant", "补充回答"),
        ("user", repeated_query),
        ("assistant", "第二次回答"),
    ]:
        core.context_manager.add_message(role=role, content=content, session_id=core.current_session_id)

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.DATA,
            {
                "primary": "DATA",
                "domain": None,
                "logic": None,
                "needs_kb": False,
                "needs_data": True,
                "mix_mode": None,
                "confidence": 0.95,
            },
        ),
    )
    monkeypatch.setattr(
        core,
        "_handle_chat_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("data queries should not use chat path")),
    )

    class _HistoryCapturingAgent:
        def run(self, query, file_path=None, session_messages=None, progress_callback=None):
            agent_calls.append({
                "query": query,
                "file_path": file_path,
                "session_messages": list(session_messages or []),
            })
            return {
                "status": "success",
                "intent": "DATA",
                "response": "进入 agent 分析",
                "answer": "进入 agent 分析",
                "tool_calls_log": [],
                "chart_files": [],
                "interactive_charts": {},
                "tables": [],
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_agent", lambda: _HistoryCapturingAgent())

    result = core.process_query(repeated_query)

    assert result["status"] == "success"
    repeated_user_messages = [
        message
        for message in agent_calls[-1]["session_messages"]
        if message["role"] == "user" and message["content"] == repeated_query
    ]
    assert len(repeated_user_messages) == 2
    assert agent_calls[-1]["session_messages"][-1]["role"] == "assistant"
    assert agent_calls[-1]["session_messages"][-1]["content"] == "第二次回答"


def test_process_query_streams_rag_without_agent(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    fake_kb = FakeKBEngine()

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            main_workflow.IntentType.RAG,
            {
                "primary": "RAG",
                "domain": None,
                "logic": None,
                "needs_kb": True,
                "needs_data": False,
                "mix_mode": None,
                "confidence": 0.94,
            },
        ),
    )
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_kb)
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("pure rag should not require the heavy agent path")),
    )

    events = []
    result = core.process_query(
        "公司的请假流程是什么？",
        status_callback=lambda event, data: events.append((event, data)),
    )

    assert result["status"] == "success"
    assert result["intent"] == "RAG"
    assert result["response_streamed"] is True
    assert fake_kb.queries == ["公司的请假流程是什么？"]
    assert any(event == "tool" and data["name"] == "query_knowledge_base" for event, data in events)
    assert any(event == "token" for event, _ in events)


def test_auto_compresses_context_and_reuses_summary_in_chat(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    monkeypatch.setattr(
        core.context_manager,
        "_resolve_context_settings",
        lambda **kwargs: {
            "context_auto_compress_enabled": True,
            "context_auto_compress_threshold": 2,
            "context_summary_refresh_interval": 100,
            "recent_messages_with_summary": 8,
        },
    )

    summary_calls = []

    def fake_summary(conversation_text: str) -> str:
        summary_calls.append(conversation_text)
        return "压缩后的上下文摘要"

    monkeypatch.setattr(core.context_manager, "_generate_summary", fake_summary)
    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", domain=None, logic=None),
    )

    captured_histories = []

    class _SummaryAwareChatEngine:
        def chat(self, query, session_messages=None, status_callback=None, has_file=False):
            captured_histories.append(list(session_messages or []))
            return {
                "status": "success",
                "intent": "CHAT",
                "response": f"收到：{query}",
                "answer": f"收到：{query}",
                "tool_calls_log": [],
                "sources": [],
                "response_streamed": True,
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_chat_engine", lambda: _SummaryAwareChatEngine())
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("chat queries should not reach agent path")),
    )

    first = core.process_query("第一轮问候")
    assert first["status"] == "success"
    assert core.context_manager.get_current_session().context_summary == "压缩后的上下文摘要"
    assert len(summary_calls) == 1

    second = core.process_query("请简单回应我")
    assert second["status"] == "success"
    assert len(summary_calls) == 1
    assert any(
        message["role"] == "system" and "压缩后的上下文摘要" in message["content"]
        for message in captured_histories[-1]
    )


def test_auto_compress_refreshes_after_new_messages_cross_interval(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    monkeypatch.setattr(
        core.context_manager,
        "_resolve_context_settings",
        lambda **kwargs: {
            "context_auto_compress_enabled": True,
            "context_auto_compress_threshold": 2,
            "context_summary_refresh_interval": 2,
            "recent_messages_with_summary": 8,
        },
    )

    summary_versions = []

    def fake_summary(conversation_text: str) -> str:
        version = f"摘要版本{len(summary_versions) + 1}"
        summary_versions.append((version, conversation_text))
        return version

    monkeypatch.setattr(core.context_manager, "_generate_summary", fake_summary)
    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", domain=None, logic=None),
    )

    class _ChatEngine:
        def chat(self, query, session_messages=None, status_callback=None, has_file=False):
            return {
                "status": "success",
                "intent": "CHAT",
                "response": f"回复：{query}",
                "answer": f"回复：{query}",
                "tool_calls_log": [],
                "sources": [],
                "response_streamed": True,
                "logic": None,
                "domain": None,
            }

    monkeypatch.setattr(core, "_ensure_chat_engine", lambda: _ChatEngine())
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("chat queries should not reach agent path")),
    )

    core.process_query("第一轮")
    assert core.context_manager.get_current_session().context_summary == "摘要版本1"

    core.process_query("第二轮")
    assert core.context_manager.get_current_session().context_summary == "摘要版本2"
    assert len(summary_versions) == 2
