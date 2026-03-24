import json
from pathlib import Path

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
