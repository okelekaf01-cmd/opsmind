import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from src.agent import OpsMindAgent


class FakeKnowledgeEngine:
    def ask_knowledge_base(self, query: str):
        return {"status": "success", "answer": f"回答:{query}", "sources": ["kb"]}


class FakeDataEngine:
    def load_data(self, file_path: str):
        return pd.DataFrame({"name": ["alice"], "score": [95]})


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


def test_agent_adds_failure_reflection_before_forced_final_answer(tmp_path, monkeypatch):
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
