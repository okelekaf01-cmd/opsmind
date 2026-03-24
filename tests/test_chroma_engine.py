import json
import sqlite3
from types import SimpleNamespace

from src.services.chroma_engine import (
    ChromaKBEngine,
    build_collection_config_json,
    repair_legacy_chroma_configs,
)


def test_build_collection_config_json_preserves_space():
    config = json.loads(build_collection_config_json("cosine"))

    assert config["_type"] == "CollectionConfigurationInternal"
    assert config["hnsw_configuration"]["_type"] == "HNSWConfigurationInternal"
    assert config["hnsw_configuration"]["space"] == "cosine"


def test_repair_legacy_chroma_configs_updates_empty_configs(tmp_path):
    sqlite_path = tmp_path / "chroma.sqlite3"
    conn = sqlite3.connect(sqlite_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE collections (
            id TEXT PRIMARY KEY,
            name TEXT,
            config_json_str TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE collection_metadata (
            collection_id TEXT,
            key TEXT,
            str_value TEXT,
            int_value INTEGER,
            float_value REAL
        )
        """
    )
    cur.execute(
        "INSERT INTO collections (id, name, config_json_str) VALUES (?, ?, ?)",
        ("col-1", "opsmind_kb_api", "{}"),
    )
    cur.execute(
        """
        INSERT INTO collection_metadata (collection_id, key, str_value, int_value, float_value)
        VALUES (?, ?, ?, NULL, NULL)
        """,
        ("col-1", "hnsw:space", "cosine"),
    )
    conn.commit()
    conn.close()

    repaired = repair_legacy_chroma_configs(str(tmp_path))

    assert repaired == 1

    conn = sqlite3.connect(sqlite_path)
    cur = conn.cursor()
    repaired_json = cur.execute(
        "SELECT config_json_str FROM collections WHERE id = ?",
        ("col-1",),
    ).fetchone()[0]
    conn.close()

    repaired_config = json.loads(repaired_json)
    assert repaired_config["_type"] == "CollectionConfigurationInternal"
    assert repaired_config["hnsw_configuration"]["space"] == "cosine"


def test_ask_knowledge_base_retries_with_rewritten_query_when_initial_hits_are_irrelevant():
    class _FakeCollection:
        def __init__(self):
            self.queries = []

        def count(self):
            return 2

        def query(self, query_embeddings, n_results, include):
            search_query = query_embeddings[0]
            self.queries.append(search_query)
            if search_query == "迟到罚多少钱":
                return {
                    "documents": [["迟到处理制度", "考勤规范"]],
                    "metadatas": [[{"source": "late-policy.md"}, {"source": "attendance.md"}]],
                    "distances": [[0.91, 0.93]],
                }
            return {
                "documents": [["迟到一次罚款 50 元，月累计三次额外通报。"]],
                "metadatas": [[{"source": "rule.md"}]],
                "distances": [[0.18]],
            }

    class _FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="根据制度，迟到一次罚款 50 元。")
                    )
                ]
            )

    engine = object.__new__(ChromaKBEngine)
    engine.collection = _FakeCollection()
    engine.chat_model = "deepseek-chat"
    engine.llm_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    engine._embed = lambda query: query
    engine._rewrite_query = lambda query: "迟到 罚款 金额 处罚 规定"

    result = ChromaKBEngine.ask_knowledge_base(engine, "迟到罚多少钱")

    assert engine.collection.queries == ["迟到罚多少钱", "迟到 罚款 金额 处罚 规定"]
    assert result["status"] == "success"
    assert result["retrieved_chunks"] == 1
    assert result["sources"] == ["rule.md"]
    assert "罚款 50 元" in result["answer"]
