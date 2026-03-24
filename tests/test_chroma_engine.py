import json
import sqlite3

from src.services.chroma_engine import (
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
