from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb
import pytest

from src.agent_harness.warehouse_build import (
    BuildProject,
    BuildRunPhase,
    BuildTest,
    BuildTestKind,
    ModelSpec,
    TestSeverity as WarehouseTestSeverity,
    WarehouseBuildGraph,
)
from src.agent_harness.warehouse_onboarding import (
    SourceProfileValidationError,
    source_profile_from_ingest_report,
)
from src.services.dataset_ingestor import DatasetIngestor


def _ingest_orders(tmp_path: Path):
    csv_dir = tmp_path / "csv"
    csv_dir.mkdir()
    (csv_dir / "orders.csv").write_text(
        "order_id,customer_id,amount\n1,10,12.50\n2,20,8.25\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "source" / "orders.duckdb"
    return DatasetIngestor(csv_dir=csv_dir, db_path=db_path).ingest_all()


def test_ingested_duckdb_profile_builds_through_existing_warehouse_graph(
    tmp_path: Path,
) -> None:
    report = _ingest_orders(tmp_path)

    source = source_profile_from_ingest_report("orders-source", report)

    schema_json = json.dumps(dict(source.schema), sort_keys=True, default=dict)
    assert Path(source.location).is_absolute()
    assert len(source.fingerprint) == 64
    assert "sample_values" not in schema_json
    assert "csv_path" not in schema_json
    assert str(tmp_path) not in schema_json
    assert source.schema["table_count"] == 1
    assert source.schema["tables"][0]["row_count"] == 2

    graph = WarehouseBuildGraph()
    project = graph.register_project(BuildProject("onboarding-project", tmp_path / "warehouse"))
    model = ModelSpec(
        model_id="orders-model",
        target_name="order_facts",
        sql=(
            "CREATE TABLE order_facts AS "
            f"SELECT order_id, customer_id, amount FROM {source.sql_namespace}.orders"
        ),
        grain="one row per order",
    )
    plan = graph.architect(
        project_id=project.project_id,
        objective="Build an order facts table from an explicitly supplied model",
        sources=(source,),
        models=(model,),
        tests=(
            BuildTest(
                test_id="orders-row-count",
                kind=BuildTestKind.ROW_COUNT,
                target_name="order_facts",
                config={"min": 2, "max": 2},
                severity=WarehouseTestSeverity.ERROR,
            ),
        ),
        rollback_description="Restore the prior managed warehouse.",
        plan_id="onboarding-plan",
    )
    approval = graph.approve(plan, actor_id="integration-reviewer")
    staged = graph.stage(plan, approval, idempotency_key="onboarding-stage")

    assert staged.phase is BuildRunPhase.STAGED
    connection = duckdb.connect(staged.staging_path, read_only=True)
    try:
        assert connection.execute(
            "SELECT order_id, customer_id, amount FROM order_facts ORDER BY order_id"
        ).fetchall() == [(1, 10, 12.5), (2, 20, 8.25)]
    finally:
        connection.close()

    repeated = source_profile_from_ingest_report("orders-source", report)
    assert repeated.fingerprint == source.fingerprint


def test_profile_rejects_a_stale_ingest_report(tmp_path: Path) -> None:
    report = _ingest_orders(tmp_path)
    connection = duckdb.connect(report.db_path)
    try:
        connection.execute("INSERT INTO orders VALUES (3, 30, 5.00)")
    finally:
        connection.close()

    with pytest.raises(SourceProfileValidationError, match="row count"):
        source_profile_from_ingest_report("orders-source", report)


def test_profile_rejects_a_source_that_changes_during_fingerprinting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = _ingest_orders(tmp_path)
    from src.agent_harness import warehouse_onboarding

    original = warehouse_onboarding._stream_sha256

    def fingerprint_then_touch(path: Path) -> str:
        digest = original(path)
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        return digest

    monkeypatch.setattr(warehouse_onboarding, "_stream_sha256", fingerprint_then_touch)

    with pytest.raises(SourceProfileValidationError, match="changed"):
        source_profile_from_ingest_report("orders-source", report)
