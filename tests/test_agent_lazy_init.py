import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from src.agent import OpsMindAgent


class FakeKnowledgeEngine:
    def ask_knowledge_base(self, query: str):
        return {"status": "success", "answer": f"回答:{query}", "sources": ["kb"]}


class FakeDataEngine:
    def load_data(self, file_path: str):
        return pd.DataFrame({"name": ["alice"], "score": [95]})


@pytest.mark.parametrize(
    ("attr_name", "getter_name"),
    [
        ("knowledge_engine", "_get_knowledge_engine"),
        ("data_engine", "_get_data_engine"),
        ("db_engine", "_get_db_engine"),
    ],
)
def test_agent_lazy_engine_factory_is_resolved_once_under_concurrency(
    tmp_path,
    attr_name,
    getter_name,
):
    calls = {"count": 0}
    call_lock = threading.Lock()

    def factory():
        with call_lock:
            calls["count"] += 1
        time.sleep(0.05)
        return object()

    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        db_engine=SimpleNamespace(),
        charts_path=str(tmp_path),
    )
    setattr(agent, attr_name, factory)

    barrier = threading.Barrier(8)
    results = []
    errors = []
    results_lock = threading.Lock()

    def worker():
        try:
            barrier.wait()
            resolved = getattr(agent, getter_name)()
            with results_lock:
                results.append(resolved)
        except Exception as exc:  # pragma: no cover - assertion below captures details
            with results_lock:
                errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(results) == 8
    assert calls["count"] == 1
    assert len({id(item) for item in results}) == 1
    assert getattr(agent, attr_name) is results[0]


def test_agent_does_not_resolve_engines_until_tool_call(tmp_path):
    calls = {"kb": 0, "data": 0}

    def get_kb():
        calls["kb"] += 1
        return FakeKnowledgeEngine()

    def get_data():
        calls["data"] += 1
        return FakeDataEngine()

    agent = OpsMindAgent(
        knowledge_engine=get_kb,
        data_engine=get_data,
        charts_path=str(tmp_path),
    )

    assert calls == {"kb": 0, "data": 0}

    rag_payload = json.loads(agent._handle_query_knowledge_base("你好"))
    assert rag_payload["status"] == "success"
    assert calls == {"kb": 1, "data": 0}

    csv_path = tmp_path / "demo.csv"
    csv_path.write_text("name,score\nalice,95\n", encoding="utf-8")

    data_payload = json.loads(agent._handle_get_data_info(str(csv_path)))
    assert data_payload["success"] is True
    assert calls == {"kb": 1, "data": 1}


def test_handle_query_knowledge_base_supports_legacy_signature_without_retrying(tmp_path):
    class LegacyKnowledgeEngine:
        def __init__(self):
            self.calls = []

        def ask_knowledge_base(self, query: str):
            self.calls.append(query)
            return {"status": "success", "answer": f"legacy:{query}", "sources": ["legacy"]}

    engine = LegacyKnowledgeEngine()
    agent = OpsMindAgent(
        knowledge_engine=engine,
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )

    payload = json.loads(
        agent._handle_query_knowledge_base(
            "差旅报销",
            session_metadata={"__user_id": "user-1"},
        )
    )

    assert payload["status"] == "success"
    assert payload["answer"] == "legacy:差旅报销"
    assert engine.calls == ["差旅报销"]


def test_handle_query_knowledge_base_passes_supported_compatibility_kwargs(tmp_path):
    class ModernKnowledgeEngine:
        def __init__(self):
            self.calls = []

        def ask_knowledge_base(
            self,
            query: str,
            metadata_filters=None,
            collection_priority=None,
        ):
            self.calls.append(
                {
                    "query": query,
                    "metadata_filters": metadata_filters,
                    "collection_priority": collection_priority,
                }
            )
            return {"status": "success", "answer": "ok", "sources": ["modern"]}

    engine = ModernKnowledgeEngine()
    agent = OpsMindAgent(
        knowledge_engine=engine,
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )

    payload = json.loads(
        agent._handle_query_knowledge_base(
            "最新制度",
            session_metadata={"__user_id": "user-42"},
        )
    )

    assert payload["status"] == "success"
    assert engine.calls == [
        {
            "query": "最新制度",
            "metadata_filters": {"uploaded_by": "user-42"},
            "collection_priority": ["enterprise", "system"],
        }
    ]


def test_handle_query_knowledge_base_does_not_swallow_real_type_errors(tmp_path):
    class BuggyKnowledgeEngine:
        def __init__(self):
            self.calls = 0

        def ask_knowledge_base(
            self,
            query: str,
            metadata_filters=None,
            collection_priority=None,
        ):
            self.calls += 1
            raise TypeError("boom from knowledge engine")

    engine = BuggyKnowledgeEngine()
    agent = OpsMindAgent(
        knowledge_engine=engine,
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )

    with pytest.raises(TypeError, match="boom from knowledge engine"):
        agent._handle_query_knowledge_base("测试")

    assert engine.calls == 1


def test_agent_marks_direct_no_tool_answers_as_chat_intent(tmp_path, monkeypatch):
    class _FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="这是直接回答。", tool_calls=[])
                    )
                ]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )
    monkeypatch.setattr(agent, "_get_client", lambda: fake_client)

    result = agent.run("解释一下什么是同比增长")

    assert result["status"] == "success"
    assert result["intent"] == "CHAT"
    assert result["answer"] == "这是直接回答。"
    assert result["sources"] == []


def test_agent_omits_none_content_from_tool_call_assistant_messages(tmp_path, monkeypatch):
    class _FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="query_knowledge_base",
                        arguments='{"query":"迟到罚多少钱"}',
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content=None, tool_calls=[tool_call])
                        )
                    ]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="最终回答", tool_calls=[])
                    )
                ]
            )

    completions = _FakeCompletions()
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )

    monkeypatch.setattr(agent, "_get_client", lambda: fake_client)
    monkeypatch.setattr(
        agent,
        "_execute_tool",
        lambda name, args, file_path, **kwargs: json.dumps({"status": "success"}, ensure_ascii=False),
    )

    result = agent.run("帮我查迟到罚款")

    assert result["status"] == "success"
    followup_messages = completions.calls[1]["messages"]
    assistant_message = next(
        message
        for message in followup_messages
        if message["role"] == "assistant" and message.get("tool_calls")
    )
    assert "content" not in assistant_message
    assert all(message.get("content", "") is not None for message in followup_messages)


def test_agent_adds_failure_reflection_as_system_message_before_forced_final_answer(tmp_path, monkeypatch):
    class _FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                tool_call = SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="query_knowledge_base",
                        arguments='{"query":"迟到罚多少钱"}',
                    ),
                )
                return SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(content="", tool_calls=[tool_call])
                        )
                    ]
                )
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="最终回答", tool_calls=[])
                    )
                ]
            )

    completions = _FakeCompletions()
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))

    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
        max_iterations=1,
    )

    monkeypatch.setattr(agent, "_get_client", lambda: fake_client)
    monkeypatch.setattr(
        agent,
        "_execute_tool",
        lambda name, args, file_path, **kwargs: json.dumps(
            {"error": "缺少 file_path，无法继续"},
            ensure_ascii=False,
        ),
    )

    result = agent.run("帮我查迟到罚款")

    assert result["status"] == "success"
    assert result["response"] == "最终回答"

    final_messages = completions.calls[1]["messages"]
    assert any(
        message["role"] == "system" and "上一轮工具调用失败" in message["content"]
        for message in final_messages
    )
    assert not any(
        message["role"] == "user" and "上一轮工具调用失败" in message["content"]
        for message in final_messages
    )
    assert completions.calls[0]["timeout"] == 60
    assert completions.calls[1]["timeout"] == 60
    assert "请停止继续调用工具" in final_messages[-1]["content"]
    assert "缺少哪些前置条件或参数" in final_messages[-1]["content"]
    assert "不要重复之前失败的参数" in final_messages[-1]["content"]


def test_agent_injects_recent_analysis_memory_from_session_metadata(tmp_path, monkeypatch):
    class _FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="好的，我会沿用上次分析继续处理。", tool_calls=[])
                    )
                ]
            )

    data_file = tmp_path / "sales.csv"
    data_file.write_text("月份,销售额\n1月,100\n", encoding="utf-8")

    completions = _FakeCompletions()
    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )
    monkeypatch.setattr(agent, "_get_client", lambda: fake_client)

    session_messages = [
        {
            "role": "assistant",
            "content": "上次我生成了柱状图。",
            "metadata": {
                "analysis_query": "分析销售趋势",
                "data_shape": "12 行 × 2 列",
                "columns": ["月份", "销售额"],
                "domain": "FINANCE",
                "logic": "TREND",
                "chart_plan": {
                    "chart_types": ["bar"],
                    "column_mappings": {"bar": {"x": "月份", "y": "销售额"}},
                },
                "table_plan": {"table_types": ["basic_stats"], "column_mappings": {}},
            },
        }
    ]

    result = agent.run(
        "换成折线图并加上环比",
        file_path=str(data_file),
        session_messages=session_messages,
    )

    assert result["status"] == "success"
    first_call_messages = completions.calls[0]["messages"]
    assert any(
        message["role"] == "system" and "最近一次数据分析的结构化记忆" in message["content"]
        for message in first_call_messages
    )
    memory_message = next(
        message["content"]
        for message in first_call_messages
        if message["role"] == "system" and "最近一次数据分析的结构化记忆" in message["content"]
    )
    assert "\"chart_types\": [\"bar\"]" in memory_message
    assert "销售额" in memory_message


def test_agent_can_reuse_chart_assets_from_current_session_memory(tmp_path, monkeypatch):
    class _FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=(
                                "我先把上次那张图拿出来：\n"
                                "[[chart_ref:memory_latest_chart_0]]\n\n"
                                "这张图可以继续作为后续对比的基线。"
                            ),
                            tool_calls=[],
                        )
                    )
                ]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )
    monkeypatch.setattr(agent, "_get_client", lambda: fake_client)

    session_messages = [
        {
            "role": "assistant",
            "content": "上次我已经生成了趋势图。",
            "metadata": {
                "analysis_query": "分析销售趋势",
                "data_shape": "12 行 × 2 列",
                "columns": ["月份", "销售额"],
                "domain": "FINANCE",
                "logic": "TREND",
                "chart_plan": {"chart_types": ["line"], "column_mappings": {}},
                "table_plan": {"table_types": [], "column_mappings": {}},
                "charts": [
                    {
                        "filename": "chart_20260325_line.html",
                        "url": "/api/charts/chart_20260325_line.html",
                        "type": "html",
                        "chart_type": "line",
                        "ref": "line",
                    }
                ],
                "response_blocks": [
                    {"type": "paragraph", "content": "这是上次的趋势图。"},
                    {"type": "chart_ref", "ref": "line"},
                ],
            },
        }
    ]

    result = agent.run(
        "把上次那张趋势图拿出来，我想继续比较。",
        file_path=None,
        session_messages=session_messages,
    )

    assert result["status"] == "success"
    assert result["chart_items"][0]["ref"] == "memory_latest_chart_0"
    assert result["response_blocks"][1]["type"] == "chart_ref"
    assert result["response_blocks"][1]["ref"] == "memory_latest_chart_0"


def test_execute_sql_returns_empty_result_when_dataframe_missing(tmp_path):
    attach_calls = []
    progress_events = []

    class FakeDBEngine:
        def execute_safe_sql(self, sql, *, session_id, conn_config):
            return {
                "dataframe": None,
                "requested_sql": sql,
                "rows": 0,
                "columns": ["dept", "headcount"],
                "truncated": False,
            }

        def handle_query_result(self, *args, **kwargs):
            raise AssertionError("handle_query_result should not run when dataframe is None")

    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        db_engine=FakeDBEngine(),
        attach_data_file=lambda file_path, session_id: attach_calls.append((file_path, session_id)),
        charts_path=str(tmp_path),
    )

    payload = json.loads(
        agent._handle_execute_sql(
            sql="SELECT dept, headcount FROM employees",
            session_id="sess-001",
            session_metadata={
                "db_connection": {
                    "name": "demo",
                    "db_type": "sqlite",
                    "database": "demo",
                    "host": "/tmp/demo.sqlite3",
                }
            },
            progress_callback=lambda event, data: progress_events.append((event, data)),
        )
    )

    assert payload["success"] is True
    assert payload["empty_result"] is True
    assert payload["mode"] == "empty"
    assert payload["preview_rows"] == []
    assert "未返回任何数据行" in payload["message"]
    assert attach_calls == []
    assert agent._last_db_query_result["mode"] == "empty"
    assert any(event == "db_query_export" for event, _ in progress_events)


def test_build_result_preserves_memory_blocks_when_analysis_result_has_response_blocks(tmp_path):
    agent = OpsMindAgent(
        knowledge_engine=FakeKnowledgeEngine(),
        data_engine=FakeDataEngine(),
        charts_path=str(tmp_path),
    )
    agent._analysis_memory_snapshot = {
        "chart_items": [
            {
                "ref": "memory_latest_chart_0",
                "filename": "memory_chart.html",
                "url": "/api/charts/memory_chart.html",
                "chart_type": "line",
            }
        ],
        "table_items": [],
    }
    agent._last_analysis_result = {
        "response_blocks": [
            {"type": "paragraph", "content": "这是本轮新生成的数据结果。"},
            {"type": "chart_ref", "ref": "fresh_chart"},
        ],
        "chart_items": [
            {
                "ref": "fresh_chart",
                "filename": "fresh_chart.html",
                "url": "/api/charts/fresh_chart.html",
                "chart_type": "bar",
            }
        ],
        "table_items": [],
    }

    result = agent._build_result(
        "先复用旧图：\n[[chart_ref:memory_latest_chart_0]]",
        tools_used=["execute_analysis"],
        tool_calls_log=[],
    )

    chart_refs = [
        block["ref"]
        for block in result["response_blocks"]
        if block.get("type") == "chart_ref"
    ]

    assert chart_refs == ["memory_latest_chart_0", "fresh_chart"]
    assert [item["ref"] for item in result["chart_items"]] == [
        "memory_latest_chart_0",
        "fresh_chart",
    ]
