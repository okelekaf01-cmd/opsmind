import sqlite3

import duckdb
import pytest
from sqlalchemy import event

from src.services.db_engine import DBConnector


@pytest.mark.parametrize("dialect", ["sqlite", "duckdb"])
def test_metadata_only_description_never_queries_sample_rows(tmp_path, dialect):
    path = tmp_path / f"metadata.{dialect}"
    connection = sqlite3.connect(str(path)) if dialect == "sqlite" else duckdb.connect(str(path))
    try:
        connection.execute('CREATE TABLE "sales archive" (amount INTEGER, private_note VARCHAR)')
        connection.execute('INSERT INTO "sales archive" VALUES (42, \'synthetic-private-cell\')')
        connection.commit()
    finally:
        connection.close()
    connector = DBConnector({"dialect": dialect, "file": str(path)})
    statements = []
    try:
        # Observe the real SQL boundary so dropping sample_rows after querying is insufficient.
        event.listen(connector._get_engine(), "before_cursor_execute",
                     lambda conn, cursor, statement, parameters, context, many: statements.append(statement))
        description = connector.describe_table("sales archive", include_samples=False)
        assert [column["name"] for column in description["columns"]] == ["amount", "private_note"]
        assert "sample_rows" not in description
        assert "synthetic-private-cell" not in str(description)
        assert statements
        assert all("information_schema.columns" in sql or "pragma_table_info" in sql for sql in statements)
        assert connector.describe_table('sales archive\"); DROP TABLE "sales archive";--', include_samples=False)["columns"] == []
        assert connector.execute_sql('SELECT COUNT(*) AS n FROM "sales archive"').rows[0]["n"] == 1
    finally:
        connector.dispose()
