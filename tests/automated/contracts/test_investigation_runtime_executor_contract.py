"""Public Runtime contracts for the opt-in Harness investigation adapter.

These tests deliberately use a local DuckDB file and the real ToolGateway
path.  They never invoke a model or a network service.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.agent_harness.persistence import SQLiteRunStore
from src.agent_harness.runtime_executor import InvestigationQueryExecutor
from src.runtime.factory import get_or_create_query_runtime
from src.runtime.legacy_executor import LegacyQueryExecutor
from src.runtime.query_runtime import (
    Principal,
    QueryOutcome,
    QueryRequest,
    QueryRuntime,
    RunContext,
    SessionSnapshot,
)


_PROJECT_SQL = Path("tests/automated/evals/golden_investigation/project.sql")


class RecordingDelegate:
    def __init__(self, payload: Mapping[str, Any] | None = None) -> None:
        self.payload = dict(payload or {"status": "success", "response": "legacy result"})
        self.calls: list[tuple[QueryRequest, RunContext, object]] = []

    def execute(self, request, context, emit):
        self.calls.append((request, context, emit))
        emit("status", {"message": "legacy path"})
        return self.payload


def _request(*, query: str = "What is all-time net revenue?", mode: str = "investigate") -> QueryRequest:
    return QueryRequest(
        session_id="session-1",
        query=query,
        principal=Principal(subject="user-1"),
        mode=mode,
    )


def _context(
    run_id: str,
    *,
    db_config: Mapping[str, Any] | None = None,
) -> RunContext:
    data: dict[str, Any] = {"dataspace_id": "project-1"}
    if db_config is not None:
        data["db_config"] = dict(db_config)
    return RunContext(
        run_id=run_id,
        snapshot=SessionSnapshot(session_id="session-1", owner_id="user-1", data=data),
        cancellation_token=threading.Event(),
    )


def _emit_collector() -> tuple[list[tuple[str, Mapping[str, Any]]], Any]:
    events: list[tuple[str, Mapping[str, Any]]] = []

    def emit(kind: str, data: Mapping[str, Any]) -> None:
        events.append((kind, dict(data)))

    return events, emit


def _duckdb_config(tmp_path: Path) -> dict[str, str]:
    duckdb = pytest.importorskip("duckdb")
    pytest.importorskip("duckdb_engine")
    path = tmp_path / "golden.duckdb"
    connection = duckdb.connect(str(path))
    try:
        connection.execute(_PROJECT_SQL.read_text(encoding="utf-8"))
    finally:
        connection.close()
    return {"dialect": "duckdb", "file": str(path)}


@pytest.mark.parametrize("mode", ["auto", "ask"])
def test_non_investigate_requests_delegate_without_copying_inputs(mode: str) -> None:
    delegate = RecordingDelegate()
    executor = InvestigationQueryExecutor(delegate)
    request = _request(mode=mode)
    context = _context(f"{mode}-run")
    events, emit = _emit_collector()

    assert executor.execute(request, context, emit) is delegate.payload
    assert delegate.calls == [(request, context, emit)]
    assert events == [("status", {"message": "legacy path"})]


@pytest.mark.parametrize(
    ("db_config", "query"),
    [
        (None, "What is all-time net revenue?"),
        ({"dialect": "duckdb", "file": "local.duckdb"}, "Summarize marketing spend."),
    ],
)
def test_missing_database_or_unsupported_objective_delegates_unchanged(
    db_config: Mapping[str, Any] | None,
    query: str,
) -> None:
    delegate = RecordingDelegate()
    executor = InvestigationQueryExecutor(delegate)
    request = _request(query=query)
    context = _context("fallback-run", db_config=db_config)
    events, emit = _emit_collector()

    assert executor.execute(request, context, emit) is delegate.payload
    assert delegate.calls == [(request, context, emit)]
    assert events[0][0] == "agent_trace"
    assert events[0][1]["level"] == "warning"
    assert events[-1] == ("status", {"message": "legacy path"})


def test_supported_local_duckdb_investigation_projects_legacy_payload_events_and_run_store(
    tmp_path: Path,
) -> None:
    config = _duckdb_config(tmp_path)
    delegate = RecordingDelegate({"status": "error", "response": "delegate must not run"})
    store = SQLiteRunStore(tmp_path / "harness-runs.db")
    executor = InvestigationQueryExecutor(delegate, run_store=store)

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        assert principal.subject == "user-1"
        return SessionSnapshot(
            session_id=session_id,
            owner_id="user-1",
            data={"dataspace_id": "project-1", "db_config": config},
        )

    async def run_contract() -> tuple[Any, list[Any]]:
        runtime = QueryRuntime(authorize=authorize, executor=executor)
        run = await runtime.start(_request())
        events = [event async for event in run.events()]
        return await run.result(), events

    try:
        result, events = asyncio.run(run_contract())
        assert result.outcome is QueryOutcome.SUCCEEDED
        assert result.legacy_payload["status"] == "success"
        assert result.legacy_payload["intent"] == "investigate"
        assert result.legacy_payload["claims"]
        assert result.response.startswith("Verified results:")
        assert delegate.calls == []
        assert store.snapshot(result.run_id).run_id == result.run_id
        assert store.events(result.run_id)
        trace_events = [event for event in events if event.kind == "trace.recorded"]
        assert trace_events
        assert any(event.data.get("_legacy_event") == "agent_trace" for event in trace_events)
        assert events[-1].kind == "run.completed"
    finally:
        store.close()


def test_waiting_input_and_safe_failure_payloads_do_not_leak_database_configuration(
    tmp_path: Path,
) -> None:
    delegate = RecordingDelegate()
    executor = InvestigationQueryExecutor(delegate)
    waiting_events, waiting_emit = _emit_collector()
    waiting = executor.execute(
        _request(query="What is March net revenue?"),
        _context("waiting-run", db_config=_duckdb_config(tmp_path)),
        waiting_emit,
    )

    assert waiting["status"] == "waiting"
    assert "order date" in waiting["response"]
    assert waiting["intent"] == "investigate"
    assert delegate.calls == []
    assert any(kind == "agent_trace" for kind, _ in waiting_events)

    secret = "must-not-appear-in-payload-or-events"

    def failing_connector(config: Mapping[str, Any]) -> Any:
        raise RuntimeError(f"connection failed for {config['password']}")

    failed_events, failed_emit = _emit_collector()
    failed = InvestigationQueryExecutor(
        delegate,
        connector_factory=failing_connector,
    ).execute(
        _request(),
        _context(
            "failed-run",
            db_config={"dialect": "duckdb", "file": "ignored.duckdb", "password": secret},
        ),
        failed_emit,
    )

    public_values = f"{failed!r}{failed_events!r}"
    assert failed["status"] == "error"
    assert failed["intent"] == "investigate"
    assert secret not in public_values
    assert "ignored.duckdb" not in public_values
    assert delegate.calls == []


class _FactoryDatabase:
    def __init__(self, db_path: Path) -> None:
        self.db_path = str(db_path)

    def get_session(self, session_id: str, user_id: str | None = None) -> None:
        return None


class _FactoryCore:
    def __init__(self, db_path: Path) -> None:
        self.context_manager = SimpleNamespace(db=_FactoryDatabase(db_path))

    def create_query_scope(self) -> object:
        raise AssertionError("factory construction must not create a Legacy query scope")


def test_factory_defaults_to_legacy_supports_harness_opt_in_and_rejects_invalid_modes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("OPSMIND_AGENT_RUNTIME", raising=False)
    default_runtime = get_or_create_query_runtime(_FactoryCore(tmp_path / "default.db"))
    assert isinstance(default_runtime._executor, LegacyQueryExecutor)

    monkeypatch.setenv("OPSMIND_AGENT_RUNTIME", "harness")
    harness_runtime = get_or_create_query_runtime(_FactoryCore(tmp_path / "harness.db"))
    harness_executor = harness_runtime._executor
    assert isinstance(harness_executor, InvestigationQueryExecutor)
    assert isinstance(harness_executor._delegate, LegacyQueryExecutor)
    assert isinstance(harness_executor._run_store, SQLiteRunStore)

    monkeypatch.setenv("OPSMIND_AGENT_RUNTIME", "unsafe")
    with pytest.raises(ValueError, match="legacy.*harness"):
        get_or_create_query_runtime(_FactoryCore(tmp_path / "invalid.db"))

    harness_executor._run_store.close()
