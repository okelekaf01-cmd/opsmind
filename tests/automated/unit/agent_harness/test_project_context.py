from __future__ import annotations

from pathlib import Path

import pytest

from src.agent_harness.context import ContextCompiler, NodeKind, serialize_context_snapshot
from src.agent_harness.project_context import (
    ProjectContextAssembler,
    ProjectContextInputs,
)
from src.agent_harness.kernel import HarnessKernel
from src.agent_harness.protocol import AgentRunState, BudgetLedger, Objective, TaskKind
from src.services.db_engine import DBConnector


def _state() -> AgentRunState:
    return HarnessKernel().start(
        run_id="run-1",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate orders revenue"),
        budget=BudgetLedger(max_steps=5, max_model_calls=2, max_tool_calls=5),
    ).state


def test_unknown_cycles_are_dropped_and_column_scanning_does_not_visit_omitted_tail():
    ignored = {}
    ignored["cycle"] = ignored
    columns = [{"name": f"col_{i}", "type": "INTEGER"} for i in range(4)]
    columns.append({"api_key": "omitted-secret"})
    snapshot = ProjectContextAssembler(max_columns_per_table=1).build(
        authorized_project_id="project-1", objective="inspect table",
        schema=({"table": "table_a", "columns": columns, "ignored": ignored},),
    )
    serialized = str(serialize_context_snapshot(snapshot))
    assert "omitted-secret" not in serialized
    assert "cycle" not in serialized
    assert '"input_omitted_column_count":1' in serialized


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_nonfinite_context_numbers_are_rejected(value):
    with pytest.raises(ValueError):
        ProjectContextAssembler().build(
            authorized_project_id="project-1", objective="inspect table",
            schema=({"table": "table_a", "row_count": value},),
        )


def test_build_is_content_addressed_and_compiler_consumable() -> None:
    assembler = ProjectContextAssembler()
    payload = {
        "authorized_project_id": "project-1",
        "objective": "Investigate orders revenue",
        "catalog": ("orders",),
        "schema": (
            {
                "table": "orders",
                "columns": (
                    {"name": "order_id", "type": "BIGINT", "nullable": False},
                    {"name": "revenue", "type": "DECIMAL", "nullable": True},
                ),
                "primary_keys": ("order_id",),
            },
        ),
        "metrics": (
            {
                "name": "net_revenue",
                "formula": "sum(revenue)",
                "source_tables": ("orders",),
            },
        ),
        "source_provenance": {
            "catalog": "tool_gateway:catalog",
            "schema": "db_connector:describe_table",
            "metrics": "session:metric_definitions",
        },
    }

    first = assembler.build(**payload)
    second = assembler.build(**payload)

    assert first == second
    assert first.project_revision.startswith("sha256:")
    assert all(block.version.startswith("sha256:") for block in first.blocks)
    compiled = ContextCompiler(first).compile(
        state=_state(),
        node=NodeKind.PLAN,
        token_budget=2_000,
    )
    assert compiled.snapshot_id == first.snapshot_id
    assert '"table":"orders"' in compiled.content

    changed = assembler.build(**{
        **payload,
        "metrics": (
            {
                "name": "net_revenue",
                "formula": "sum(revenue) - sum(refunds)",
                "source_tables": ("orders",),
            },
        ),
    })
    assert changed.project_revision != first.project_revision


def test_build_prioritizes_relevant_tables_and_reports_omissions() -> None:
    snapshot = ProjectContextAssembler(max_tables=1, max_columns_per_table=1).build(
        authorized_project_id="project-1",
        objective="Investigate orders revenue",
        catalog=("archive", "orders"),
        schema=(
            {"table": "archive", "columns": ({"name": "archive_id", "type": "BIGINT"},)},
            {
                "table": "orders",
                "columns": (
                    {"name": "order_id", "type": "BIGINT"},
                    {"name": "revenue", "type": "DECIMAL"},
                ),
            },
        ),
    )
    serialized = serialize_context_snapshot(snapshot)
    text = str(serialized)

    assert "orders" in text
    assert '"omitted_table_count":1' in str(serialized["blocks"])
    assert '"omitted_column_count":1' in str(serialized["blocks"])
    assert '"table":"archive"' not in str(serialized["blocks"])


def test_schema_allowlist_omits_dbconnector_samples_and_config() -> None:
    snapshot = ProjectContextAssembler().build(
        authorized_project_id="project-1",
        objective="Inspect customers",
        catalog=("customers",),
        schema=(
            {
                "table": "customers",
                "columns": ({"name": "email", "type": "VARCHAR", "nullable": True},),
                "primary_keys": (),
                "sample_rows": ({"email": "private@example.com", "api_token": "secret-value"},),
            },
        ),
    )
    serialized = serialize_context_snapshot(snapshot)
    text = str(serialized)

    assert "private@example.com" not in text
    assert "secret-value" not in text
    assert "sample_rows" not in text
    assert '"name":"email"' in text
    assert snapshot.blocks[1].trusted is False

    changed_sample = ProjectContextAssembler().build(
        authorized_project_id="project-1",
        objective="Inspect customers",
        catalog=("customers",),
        schema=(
            {
                "table": "customers",
                "columns": ({"name": "email", "type": "VARCHAR", "nullable": True},),
                "primary_keys": (),
                "sample_rows": ({"email": "different@example.com"},),
            },
        ),
    )
    assert changed_sample.project_revision == snapshot.project_revision


def test_rejects_obvious_secret_keys_and_paths() -> None:
    assembler = ProjectContextAssembler()
    with pytest.raises(ValueError, match="forbidden key"):
        assembler.build(
            authorized_project_id="project-1",
            objective="Revenue",
            metrics=({"name": "revenue", "api_key": "do-not-store"},),
        )

    with pytest.raises(ValueError, match="file paths"):
        assembler.build(
            authorized_project_id="project-1",
            objective="Revenue",
            business_instructions=(r"Read D:\private\warehouse.duckdb",),
        )

    with pytest.raises(ValueError, match="credential assignments"):
        assembler.build(
            authorized_project_id="project-1",
            objective="Revenue",
            business_instructions=("api_key: do-not-store",),
        )


def test_provider_is_an_explicit_alternative_and_instructions_are_untrusted() -> None:
    class Provider:
        def load(self, *, authorized_project_id: str, objective: str) -> ProjectContextInputs:
            assert authorized_project_id == "project-1"
            assert objective == "Use approved revenue definition"
            return ProjectContextInputs(
                project_id="project-1",
                catalog=("orders",),
                business_instructions=("Use settled orders only",),
                source_provenance={"business_instructions": "session:approved_business_context"},
            )

    snapshot = ProjectContextAssembler().build(
        authorized_project_id="project-1",
        objective="Use approved revenue definition",
        provider=Provider(),
    )
    instruction = next(block for block in snapshot.blocks if "business_instructions" in block.block_id)
    assert instruction.trusted is False
    assert instruction.source == "session:approved_business_context"

    with pytest.raises(ValueError, match="cannot be combined"):
        ProjectContextAssembler().build(
            authorized_project_id="project-1",
            objective="Revenue",
            provider=Provider(),
            catalog=("orders",),
        )

    class WrongProjectProvider:
        def load(self, *, authorized_project_id: str, objective: str) -> ProjectContextInputs:
            return ProjectContextInputs(project_id="project-2", catalog=("orders",))

    with pytest.raises(PermissionError, match="different project"):
        ProjectContextAssembler().build(
            authorized_project_id="project-1",
            objective="Revenue",
            provider=WrongProjectProvider(),
        )


def test_input_scanning_is_bounded_and_reported_before_sanitization() -> None:
    relations = tuple(
        {
            "from_table": "orders",
            "from_col": f"customer_id_{index}",
            "to_table": "customers",
            "to_col": "customer_id",
        }
        for index in range(4)
    ) + ({"api_key": "must-never-be-inspected-or-serialized"},)

    snapshot = ProjectContextAssembler(max_relations=1).build(
        authorized_project_id="project-1",
        objective="Join orders and customers",
        catalog=("orders", "customers"),
        relations=relations,
    )
    serialized = str(serialize_context_snapshot(snapshot))

    assert "must-never-be-inspected-or-serialized" not in serialized
    assert '"input_omitted":1' in serialized
    assert '"input_omitted_count":1' in serialized
    assert '"omitted_count":4' in serialized


def test_long_allowed_text_is_truncated_with_an_explicit_marker() -> None:
    snapshot = ProjectContextAssembler(max_text_chars=16).build(
        authorized_project_id="project-1",
        objective="Revenue",
        business_instructions=("Use the approved settled order revenue definition",),
    )

    serialized = str(serialize_context_snapshot(snapshot))
    assert "...[truncated]" in serialized
    assert '"long_text":"truncated_with_inline_marker"' in serialized


def test_real_duckdb_description_can_be_safely_assembled(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    database_path = tmp_path / "context.duckdb"
    connection = duckdb.connect(str(database_path))
    try:
        connection.execute("CREATE TABLE customers(customer_id BIGINT, email VARCHAR)")
        connection.execute("INSERT INTO customers VALUES (1, 'row-sample@example.com')")
    finally:
        connection.close()

    connector = DBConnector({"dialect": "duckdb", "file": str(database_path)})
    try:
        catalog = connector.list_tables()
        description = connector.describe_table("customers")
    finally:
        connector.dispose()

    assert description["sample_rows"]
    snapshot = ProjectContextAssembler().build(
        authorized_project_id="project-1",
        objective="Inspect customer schema",
        catalog=tuple(catalog),
        schema=(description,),
        source_provenance={
            "catalog": "db_connector:list_tables",
            "schema": "db_connector:describe_table",
        },
    )
    serialized = serialize_context_snapshot(snapshot)

    assert "row-sample@example.com" not in str(serialized)
    assert '"table":"customers"' in str(serialized["blocks"])
