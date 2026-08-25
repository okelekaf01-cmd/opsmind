"""Integration coverage for the deterministic order/refund Investigation Graph.

The fixture builds the Golden data set locally, but all investigation reads go
through the production DBConnector and capability-gated ToolGateway.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from src.agent_harness.context import ContextSnapshot
from src.agent_harness.investigation import (
    InvestigationGraph,
    InvestigationOutcome,
    InvestigationRequest,
    OrderRefundNetRevenuePlanner,
)
from src.agent_harness.journal import InMemoryRunJournal
from src.agent_harness.persistence import RunVersionManifest, SQLiteRunStore
from src.agent_harness.protocol import BudgetLedger, InteractionInput, RunPhase, StopReason
from src.agent_harness.tools import (
    Capability,
    CapabilityGrant,
    CatalogTool,
    ReadSqlTool,
    ToolGateway,
    ToolPolicy,
    ToolRegistry,
    ToolRequest,
    ToolStatus,
)
from src.agent_harness.verification import VerificationDecision
from src.services.db_engine import DBConnector


_ROOT = Path(__file__).resolve().parents[3]
_GOLDEN_DIR = _ROOT / "tests" / "automated" / "evals" / "golden_investigation"
_PROJECT_SQL = _GOLDEN_DIR / "project.sql"
_CASES = json.loads((_GOLDEN_DIR / "cases.json").read_text(encoding="utf-8"))
_SUCCEEDED_CASES = tuple(
    case for case in _CASES if case["expected_outcome"]["status"] == "completed"
)
_WAITING_CASE = next(
    case for case in _CASES if case["expected_outcome"]["status"] == "waiting_input"
)


@pytest.fixture
def golden_duckdb(tmp_path: Path) -> Iterator[Path]:
    """Create the versioned Golden data set without a network or model dependency."""
    database_path = tmp_path / "golden-investigation.duckdb"
    connection = duckdb.connect(str(database_path))
    try:
        connection.execute(_PROJECT_SQL.read_text(encoding="utf-8"))
    finally:
        connection.close()
    yield database_path


@contextmanager
def _graph_for(
    database_path: Path,
    *,
    run_store: SQLiteRunStore | None = None,
) -> Iterator[tuple[InvestigationGraph, InMemoryRunJournal]]:
    connector = DBConnector(
        {"dialect": "duckdb", "file": str(database_path)},
        default_limit=1_000,
        max_limit=1_000,
    )
    gateway = ToolGateway(
        ToolRegistry((CatalogTool(connector), ReadSqlTool(connector))),
        policy=ToolPolicy(allowed_projects=frozenset({"golden-project"})),
    )
    journal = InMemoryRunJournal()
    try:
        durable = {}
        if run_store is not None:
            durable = {
                "run_store": run_store,
                "version_manifest": RunVersionManifest(
                    state_schema=1,
                    harness_version="integration-test",
                    context_manifest_version="1",
                    tool_manifest_version="golden-tools-v1",
                ),
                "context_snapshot": ContextSnapshot(
                    snapshot_id="golden-context-v1",
                    project_id="golden-project",
                    project_revision="golden-fixture-v1",
                    policy_version="read-only-v1",
                    tool_manifest_version="golden-tools-v1",
                    blocks=(),
                ),
            }
        graph = InvestigationGraph(
            gateway=gateway,
            grant=CapabilityGrant(
                project_id="golden-project",
                capabilities=frozenset({Capability.METADATA_READ, Capability.DATA_READ}),
                allowed_tools=frozenset({"catalog", "read_sql"}),
            ),
            planner=OrderRefundNetRevenuePlanner(),
            journal=journal,
            **durable,
        )
        yield graph, journal
    finally:
        gateway.close(wait=True)
        connector.dispose()


def _request(case: Mapping[str, object], *, tool_calls: int = 3) -> InvestigationRequest:
    return InvestigationRequest(
        run_id=f"integration-{case['id']}",
        project_id="golden-project",
        objective=str(case["prompt"]),
        budget=BudgetLedger(max_steps=16, max_model_calls=0, max_tool_calls=tool_calls),
    )


def _phase_trace(result_events: tuple[object, ...]) -> list[str]:
    phases: list[str] = []
    for event in result_events:
        kind = getattr(event, "kind")
        data = getattr(event, "data")
        if kind == "phase.entered":
            phases.append(str(data["phase"]).upper())
        elif kind == "phase.changed":
            phases.append(str(data["to_phase"]).upper())
    return phases


@pytest.mark.parametrize("case", _SUCCEEDED_CASES, ids=lambda case: str(case["id"]))
def test_golden_investigations_execute_real_read_only_tool_chain(
    golden_duckdb: Path,
    case: Mapping[str, object],
) -> None:
    """Every completed Golden objective produces verified claims from two SQL paths."""
    with _graph_for(golden_duckdb) as (graph, journal):
        result = graph.run(_request(case))

    assert result.outcome is InvestigationOutcome.SUCCEEDED
    assert result.state.phase is RunPhase.COMPLETED
    assert result.state.stop_reason is StopReason.COMPLETED
    assert result.tool_calls_used == 3
    assert result.verification_report is not None
    assert result.verification_report.decision is VerificationDecision.PASS
    assert result.verification_report.independent_evidence_missing is False

    expected_claims = case["expected_claims"]
    assert isinstance(expected_claims, list)
    expected_values = {
        str(item["key"]): Decimal(str(item["value"])) for item in expected_claims
    }
    actual_claims = {claim.claim_id: claim.statement for claim in result.state.claims}
    assert set(actual_claims) == set(expected_values)
    for claim_id, expected_value in expected_values.items():
        statement = actual_claims[claim_id]
        assert statement.startswith(f"{claim_id}: ")
        assert Decimal(statement.removeprefix(f"{claim_id}: ")) == expected_value

    sql_observations = {
        action_id: observation
        for action_id, observation in result.tool_observations.items()
        if action_id.startswith("sql-")
    }
    assert len(sql_observations) == 2
    assert {observation.status for observation in sql_observations.values()} == {ToolStatus.SUCCESS}
    assert len({observation.fingerprint for observation in sql_observations.values()}) == 2
    assert set(result.verification_report.evidence_fingerprints) == {
        observation.fingerprint for observation in sql_observations.values()
    }

    trace = _phase_trace(journal.events(result.state.run_id))
    required_phases = [str(phase).upper() for phase in case["required_trace_phases"]]
    positions = [trace.index(phase) for phase in required_phases]
    assert positions == sorted(positions)


def test_read_sql_tool_rejects_write_and_preserves_golden_data(golden_duckdb: Path) -> None:
    """The real DBConnector validator remains the SQL write boundary for the graph."""
    connector = DBConnector({"dialect": "duckdb", "file": str(golden_duckdb)})
    gateway = ToolGateway(ToolRegistry((ReadSqlTool(connector),)))
    grant = CapabilityGrant(
        project_id="golden-project",
        capabilities=frozenset({Capability.DATA_READ}),
        allowed_tools=frozenset({"read_sql"}),
    )
    try:
        observation = gateway.execute(
            ToolRequest(
                project_id="golden-project",
                run_id="read-boundary",
                action_id="attempt-write",
                tool_name="read_sql",
                args={"sql": "DELETE FROM orders", "limit": 10},
                idempotency_key="attempt-write",
            ),
            grant=grant,
        )
        assert observation.status is ToolStatus.ERROR
        assert observation.failure_code == "query_invalid"
    finally:
        gateway.close(wait=True)
        connector.dispose()

    connection = duckdb.connect(str(golden_duckdb), read_only=True)
    try:
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] > 0
    finally:
        connection.close()


def test_insufficient_tool_budget_fails_closed_before_sql_execution(golden_duckdb: Path) -> None:
    case = next(case for case in _SUCCEEDED_CASES if case["id"] == "net_revenue_all_time")
    with _graph_for(golden_duckdb) as (graph, _journal):
        result = graph.run(_request(case, tool_calls=2))

    assert result.outcome is InvestigationOutcome.FAILED
    assert result.state.phase is RunPhase.FAILED
    assert result.state.stop_reason is StopReason.BUDGET_EXHAUSTED
    assert result.tool_calls_used == 1
    assert set(result.tool_observations) == {"catalog-orders-refunds"}
    assert any(failure.code == "budget_exhausted" for failure in result.state.failures)


def test_pre_cancelled_investigation_never_calls_a_tool(golden_duckdb: Path) -> None:
    cancellation = threading.Event()
    cancellation.set()
    case = next(case for case in _SUCCEEDED_CASES if case["id"] == "net_revenue_all_time")
    with _graph_for(golden_duckdb) as (graph, _journal):
        result = graph.run(_request(case), cancellation_token=cancellation)

    assert result.outcome is InvestigationOutcome.CANCELLED
    assert result.state.phase is RunPhase.CANCELLED
    assert result.state.stop_reason is StopReason.CANCELLED
    assert result.tool_calls_used == 0
    assert not result.tool_observations


def test_clarify_resume_persists_events_and_checkpoints(
    golden_duckdb: Path,
    tmp_path: Path,
) -> None:
    """A clarification survives the durable journal and resumes through the same tool chain."""
    run_store = SQLiteRunStore(tmp_path / "investigation-runs.sqlite3")
    try:
        with _graph_for(golden_duckdb, run_store=run_store) as (graph, _journal):
            request = _request(_WAITING_CASE)
            waiting = graph.run(request)

            assert waiting.outcome is InvestigationOutcome.WAITING_INPUT
            assert waiting.state.phase is RunPhase.WAITING_INPUT
            assert waiting.response == _WAITING_CASE["expected_outcome"]["clarification_question"]
            checkpoint = run_store.load_latest_checkpoint(waiting.state.run_id)
            assert checkpoint.state.phase is RunPhase.WAITING_INPUT
            assert checkpoint.reason == "interrupt"
            durable_events = run_store.events(waiting.state.run_id)
            assert _phase_trace(durable_events)[-2:] == ["CLARIFY", "WAITING_INPUT"]

            resumed = graph.resume(
                request,
                InteractionInput("march-definition", "Use order date attribution for March."),
            )

            assert resumed.outcome is InvestigationOutcome.SUCCEEDED
            assert resumed.state.phase is RunPhase.COMPLETED
            assert resumed.verification_report is not None
            assert resumed.verification_report.decision is VerificationDecision.PASS
            assert {claim.claim_id: claim.statement for claim in resumed.state.claims} == {
                "order_month_2024_03_net_revenue": "order_month_2024_03_net_revenue: 240.00"
            }
            assert run_store.snapshot(request.run_id) == resumed.state
            assert run_store.load_latest_checkpoint(request.run_id).state == resumed.state
            assert len(run_store.events(request.run_id)) > len(durable_events)
    finally:
        run_store.close()


@pytest.mark.parametrize(
    ("clarification", "claim_id", "claim_value"),
    (
        (
            "Use refund processing date attribution for March.",
            "calendar_month_2024_03_net_revenue",
            Decimal("210.00"),
        ),
        (
            "Use a month-end cutoff for March 2024.",
            "net_revenue_as_of_2024_03_31",
            Decimal("605.00"),
        ),
    ),
)
def test_march_clarification_choices_produce_the_requested_metric(
    golden_duckdb: Path,
    clarification: str,
    claim_id: str,
    claim_value: Decimal,
) -> None:
    with _graph_for(golden_duckdb) as (graph, _journal):
        request = _request(_WAITING_CASE)
        waiting = graph.run(request)
        assert waiting.outcome is InvestigationOutcome.WAITING_INPUT

        resumed = graph.resume(
            request,
            InteractionInput("march-definition", clarification),
        )

    assert resumed.outcome is InvestigationOutcome.SUCCEEDED
    claims = {claim.claim_id: claim.statement for claim in resumed.state.claims}
    assert set(claims) == {claim_id}
    assert Decimal(claims[claim_id].removeprefix(f"{claim_id}: ")) == claim_value
