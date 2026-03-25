import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from src.services.db_engine import DBEngine, validate_sql


def test_validate_sql_rejects_multiple_statements():
    with pytest.raises(ValueError):
        validate_sql("SELECT 1; DELETE FROM demo")


def test_validate_sql_rejects_non_select():
    with pytest.raises(PermissionError):
        validate_sql("DROP TABLE demo")


def test_db_engine_executes_sqlite_query_and_exports_result(tmp_path):
    db_path = tmp_path / "demo.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE employees (dept TEXT, headcount INTEGER)")
    conn.executemany(
        "INSERT INTO employees (dept, headcount) VALUES (?, ?)",
        [("研发", 120), ("销售", 80)],
    )
    conn.commit()
    conn.close()

    engine = DBEngine(
        export_dir=tmp_path / "exports",
        charts_dir=tmp_path / "charts",
        allowed_sqlite_roots=[tmp_path],
    )
    conn_config = {
        "name": "临时 SQLite",
        "db_type": "sqlite",
        "host": str(db_path),
        "port": None,
        "database": "demo",
        "username": None,
        "password_enc": None,
    }

    result = engine.execute_safe_sql(
        "SELECT dept, headcount FROM employees ORDER BY headcount DESC",
        session_id="sess-001",
        conn_config=conn_config,
    )

    assert result["rows"] == 2
    assert result["columns"] == ["dept", "headcount"]

    attached = {}
    payload = engine.handle_query_result(
        pd.DataFrame(result["dataframe"]),
        session_id="sess-001",
        sql=result["requested_sql"],
        status_callback=None,
        attach_file=lambda file_path, session_id: attached.update({
            "file_path": file_path,
            "session_id": session_id,
        }),
    )

    assert payload["mode"] == "inline"
    assert payload["total_rows"] == 2
    assert payload["preview_rows"][0]["dept"] == "研发"
    assert attached["session_id"] == "sess-001"
    assert Path(attached["file_path"]).exists()
