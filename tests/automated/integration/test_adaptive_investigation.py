"""Offline integration coverage for model-planned local investigations."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import pytest

from src.agent_harness.model_planner import ModelPlanRequest, ModelPlanResponse
from src.agent_harness.persistence import SQLiteRunStore
from src.agent_harness.protocol import StopReason
from src.agent_harness.runtime_executor import (
    InvestigationBudgetPreset,
    InvestigationQueryExecutor,
)
from src.runtime.query_runtime import (
    Principal,
    QueryOutcome,
    QueryRequest,
    QueryRuntime,
    RunContext,
    SessionSnapshot,
)


_PROJECT_ID = "adaptive-project"
_SAMPLE_SECRET = "synthetic-sample-secret-must-not-enter-model-context"
_PRESETS = {
    "fast": InvestigationBudgetPreset(
        max_steps=60,
        max_model_calls=3,
        max_tool_calls=16,
    )
}


class RecordingDelegate:
    def __init__(self) -> None:
        self.calls: list[tuple[QueryRequest, RunContext]] = []

    def execute(self, request: QueryRequest, context: RunContext, emit: Any) -> Mapping[str, Any]:
        self.calls.append((request, context))
        return {"status": "success", "response": "unexpected legacy response"}


class ScriptedPlanningModel:
    def __init__(
        self,
        responses: Sequence[str],
        *,
        cancel_on_call: threading.Event | None = None,
    ) -> None:
        self._responses = list(responses)
        self._cancel_on_call = cancel_on_call
        self.calls: list[ModelPlanRequest] = []
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def __call__(self, request: ModelPlanRequest) -> ModelPlanResponse:
        self.calls.append(request)
        if self._cancel_on_call is not None:
            self._cancel_on_call.set()
        if not self._responses:
            raise AssertionError("scripted model received an unexpected call")
        return ModelPlanResponse(
            self._responses.pop(0),
            input_tokens=31,
            output_tokens=19,
        )


def _database(tmp_path: Path) -> dict[str, str]:
    path = tmp_path / "adaptive.duckdb"
    connection = duckdb.connect(str(path))
    try:
        connection.execute(
            """
            CREATE TABLE ledger_x9 (
                record_code VARCHAR,
                net_units DECIMAL(12, 2),
                private_note VARCHAR
            );
            INSERT INTO ledger_x9 VALUES
                ('r-a', 10.00, ?),
                ('r-b', 32.00, 'ordinary synthetic row');
            """,
            [_SAMPLE_SECRET],
        )
    finally:
        connection.close()
    return {"dialect": "duckdb", "file": str(path)}


def _plan(*, primary_sql: str | None = None, independent_sql: str | None = None) -> str:
    primary = primary_sql or (
        "SELECT 'adaptive_total' AS claim_key, "
        "SUM(net_units) AS claim_value FROM ledger_x9"
    )
    independent = independent_sql or (
        "SELECT 'adaptive_total' AS claim_key, "
        "(SELECT SUM(net_units) FROM ledger_x9) AS claim_value"
    )
    return json.dumps(
        {
            "plan": ["Compute the requested metric", "Cross-check it independently"],
            "hypotheses": ["The independent calculations should agree"],
            "explore_actions": [],
            "execute_actions": [
                {
                    "purpose": "Calculate the metric",
                    "tool": "read_sql",
                    "args": {"sql": primary},
                },
                {
                    "purpose": "Cross-check the metric",
                    "tool": "read_sql",
                    "args": {"sql": independent},
                },
            ],
            "claims": [
                {
                    "definition": "Sum of net_units in the authorized ledger table.",
                    "value_key": "claim_value",
                    "key_number": True,
                    "evidence_action_indexes": [1],
                    "independent_evidence_action_indexes": [2],
                }
            ],
        },
        separators=(",", ":"),
    )


def _request(query: str = "Calculate the adaptive ledger total and verify it independently.") -> QueryRequest:
    return QueryRequest(
        session_id="adaptive-session",
        query=query,
        principal=Principal(subject="adaptive-user"),
        model_preset="fast",
        mode="investigate",
    )


def _snapshot(config: Mapping[str, str]) -> SessionSnapshot:
    return SessionSnapshot(
        session_id="adaptive-session",
        owner_id="adaptive-user",
        data={
            "dataspace_id": _PROJECT_ID,
            "db_config": dict(config),
            "business_instructions": (
                "Use net_units as the approved additive metric.",
            ),
        },
    )


def _executor(
    tmp_path: Path,
    model: ScriptedPlanningModel,
    *,
    presets: Mapping[str, InvestigationBudgetPreset] = _PRESETS,
) -> tuple[InvestigationQueryExecutor, RecordingDelegate, SQLiteRunStore]:
    delegate = RecordingDelegate()
    store = SQLiteRunStore(tmp_path / "adaptive-runs.sqlite3")
    executor = InvestigationQueryExecutor(
        delegate,
        run_store=store,
        model_factory=lambda _request: model,
        presets=presets,
    )
    return executor, delegate, store


async def _run_runtime(
    executor: InvestigationQueryExecutor,
    config: Mapping[str, str],
) -> tuple[Any, list[Any]]:
    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        assert principal.subject == "adaptive-user"
        assert session_id == "adaptive-session"
        return _snapshot(config)

    runtime = QueryRuntime(authorize=authorize, executor=executor)
    run = await runtime.start(_request())
    events = [event async for event in run.events()]
    return await run.result(), events


def _assert_verified_result(result: Any, delegate: RecordingDelegate) -> None:
    assert result.outcome is QueryOutcome.SUCCEEDED
    assert result.legacy_payload["status"] == "success"
    assert result.legacy_payload["intent"] == "investigate"
    assert result.response.startswith("Verified results:")
    statement = result.legacy_payload["claims"][0]["statement"]
    assert statement.startswith("adaptive_total: ")
    assert Decimal(statement.removeprefix("adaptive_total: ")) == Decimal("42")
    assert "unexpected legacy response" not in result.response
    assert delegate.calls == []


def test_arbitrary_schema_produces_result_backed_number_and_metadata_only_context(
    tmp_path: Path,
) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel([_plan()])
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        _assert_verified_result(result, delegate)

        state = store.snapshot(result.run_id)
        checkpoint = store.load_latest_checkpoint(result.run_id)
        assert state.budget.model_calls_used == len(model.calls) == 1
        assert state.budget.tool_calls_used == 4
        assert checkpoint.context_snapshot is not None
        assert checkpoint.context_snapshot.blocks
        persisted_context = "\n".join(
            block.content for block in checkpoint.context_snapshot.blocks
        )
        assert "ledger_x9" in persisted_context
        assert _SAMPLE_SECRET not in persisted_context
        assert _SAMPLE_SECRET not in model.calls[0].prompt
        assert model.closed
    finally:
        store.close()


def test_database_overview_uses_verified_catalog_plan_without_model_retry(
    tmp_path: Path,
) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel([])
    executor, delegate, store = _executor(tmp_path, model)

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        assert principal.subject == "adaptive-user"
        assert session_id == "adaptive-session"
        return _snapshot(config)

    async def run() -> Any:
        runtime = QueryRuntime(authorize=authorize, executor=executor)
        handle = await runtime.start(_request("帮我总结一下目前数据库情况"))
        _ = [event async for event in handle.events()]
        return await handle.result()

    try:
        result = asyncio.run(run())
        assert result.outcome is QueryOutcome.SUCCEEDED
        assert result.legacy_payload["status"] == "success"
        assert result.legacy_payload["claims"][0]["statement"] == "table_count: 1"
        assert model.calls == []
        assert delegate.calls == []
        assert store.snapshot(result.run_id).budget.tool_calls_used == 4
    finally:
        store.close()


def test_malformed_first_plan_is_charged_then_retried_with_structured_feedback(
    tmp_path: Path,
) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel(["not-json", _plan()])
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        _assert_verified_result(result, delegate)

        budget = store.snapshot(result.run_id).budget
        assert budget.model_calls_used == len(model.calls) == 2
        assert budget.model_calls_used <= budget.max_model_calls
        assert "structured validation" in model.calls[1].prompt
    finally:
        store.close()


def test_failed_sql_replans_against_metadata_and_never_exposes_driver_error(
    tmp_path: Path,
) -> None:
    config = _database(tmp_path)
    broken = _plan(
        primary_sql=(
            "SELECT 'adaptive_total' AS claim_key, "
            "SUM(missing_units) AS claim_value FROM ledger_x9"
        )
    )
    model = ScriptedPlanningModel([broken, _plan()])
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        _assert_verified_result(result, delegate)

        state = store.snapshot(result.run_id)
        assert state.budget.model_calls_used == len(model.calls) == 2
        assert state.budget.tool_calls_used == 6
        assert "authorized SQL action failed" in model.calls[1].prompt
        assert "missing_units" in model.calls[1].prompt
        assert "tools 6/16" not in model.calls[1].prompt
        assert "tools 4/16" in model.calls[1].prompt
        assert _SAMPLE_SECRET not in model.calls[1].prompt
        assert "Binder" not in model.calls[1].prompt
    finally:
        store.close()


def test_verification_mismatch_replans_and_only_corrected_sql_reaches_claims(
    tmp_path: Path,
) -> None:
    config = _database(tmp_path)
    mismatched = _plan(
        independent_sql=(
            "SELECT 'adaptive_total' AS claim_key, "
            "(SELECT SUM(net_units) + 1 FROM ledger_x9) AS claim_value"
        )
    )
    model = ScriptedPlanningModel([mismatched, _plan()])
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        _assert_verified_result(result, delegate)

        state = store.snapshot(result.run_id)
        assert state.budget.model_calls_used == len(model.calls) == 2
        assert state.budget.tool_calls_used == 6
        assert "Independent verification did not confirm" in model.calls[1].prompt
        assert "43" not in result.response
        assert len(state.claims) == 1
    finally:
        store.close()


def test_zero_model_budget_fails_without_invoking_model_or_delegate(tmp_path: Path) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel([_plan()])
    zero_model = {
        "fast": InvestigationBudgetPreset(
            max_steps=60,
            max_model_calls=0,
            max_tool_calls=16,
        )
    }
    executor, delegate, store = _executor(tmp_path, model, presets=zero_model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))

        assert result.outcome is QueryOutcome.FAILED
        assert result.legacy_payload["status"] == "error"
        assert model.calls == []
        assert delegate.calls == []
        state = store.snapshot(result.run_id)
        assert state.budget.model_calls_used == 0
        assert state.budget.tool_calls_used == 0
        assert state.stop_reason is StopReason.BUDGET_EXHAUSTED
        assert model.closed
        assert not state.actions
    finally:
        store.close()


@pytest.mark.parametrize("steps", range(1, 7))
def test_small_step_budgets_have_a_durable_terminal_result(tmp_path: Path, steps: int) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel([_plan()])
    executor, delegate, store = _executor(tmp_path, model, presets={
        "fast": InvestigationBudgetPreset(max_steps=steps, max_model_calls=3, max_tool_calls=16),
    })
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        state = store.snapshot(result.run_id)
        assert state.budget.steps_used <= steps
        assert model.closed
        assert not delegate.calls
        if result.outcome is QueryOutcome.FAILED:
            assert state.stop_reason is StopReason.BUDGET_EXHAUSTED
            assert result.response == ""
        else:
            _assert_verified_result(result, delegate)
    finally:
        store.close()


def test_repeated_invalid_plans_stop_at_shared_replan_limit(tmp_path: Path) -> None:
    config = _database(tmp_path)
    model = ScriptedPlanningModel(["invalid"] * 3)
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        state = store.snapshot(result.run_id)
        assert result.outcome is QueryOutcome.FAILED
        assert result.legacy_payload["error_code"] == "planning_failed"
        assert "规划器未生成有效调查计划" in result.legacy_payload["error"]
        assert state.budget.model_calls_used == len(model.calls) == 3
        assert state.budget.tool_calls_used == 2
        assert not state.actions
        assert not delegate.calls
        assert model.closed
    finally:
        store.close()


@pytest.mark.parametrize("fault", ["nonfinite", "duplicate_claim"])
def test_invalid_claim_results_replan_before_persisting_verified_claims(tmp_path: Path, fault: str) -> None:
    config = _database(tmp_path)
    if fault == "nonfinite":
        broken = _plan(
            primary_sql="SELECT 'adaptive_total' AS claim_key, CAST('NaN' AS DOUBLE) AS claim_value",
            independent_sql="SELECT 'adaptive_total' AS claim_key, (SELECT CAST('NaN' AS DOUBLE)) AS claim_value",
        )
    else:
        payload = json.loads(_plan())
        payload["claims"] *= 2
        broken = json.dumps(payload)
    model = ScriptedPlanningModel([broken, _plan()])
    executor, delegate, store = _executor(tmp_path, model)
    try:
        result, _events = asyncio.run(_run_runtime(executor, config))
        _assert_verified_result(result, delegate)
        state = store.snapshot(result.run_id)
        assert state.budget.model_calls_used == 2
        assert len(state.claims) == 1
    finally:
        store.close()


def test_cancellation_returned_by_model_prevents_all_sql_actions(tmp_path: Path) -> None:
    config = _database(tmp_path)
    cancellation = threading.Event()
    model = ScriptedPlanningModel([_plan()], cancel_on_call=cancellation)
    executor, delegate, store = _executor(tmp_path, model)
    context = RunContext(
        run_id="cancelled-adaptive-run",
        snapshot=_snapshot(config),
        cancellation_token=cancellation,
    )
    events: list[tuple[str, Mapping[str, Any]]] = []
    try:
        payload = executor.execute(
            _request(),
            context,
            lambda kind, data: events.append((kind, dict(data))),
        )

        assert payload["status"] == "error"
        assert payload["claims"] == []
        assert model.calls and len(model.calls) == 1
        assert delegate.calls == []
        state = store.snapshot(context.run_id)
        assert state.budget.model_calls_used == 1
        assert state.budget.tool_calls_used == 2
        assert not state.actions
        assert _SAMPLE_SECRET not in repr(events)
        assert model.closed
    finally:
        store.close()
