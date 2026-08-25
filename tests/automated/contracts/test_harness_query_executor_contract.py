from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from types import MappingProxyType
from typing import Any

import pytest

from src.agent_harness import (
    BudgetLedger,
    HarnessFinalizationConflictError,
    HarnessKernel,
    HarnessQueryExecutor,
    InMemoryRunJournal,
    Objective,
    RunNotFoundError,
    RunPhase,
    TaskKind,
)
from src.runtime import (
    Principal,
    QueryOutcome,
    QueryRequest,
    QueryResult,
    QueryRuntime,
    RunContext,
    SessionSnapshot,
)


def _context(run_id: str = "run-1") -> RunContext:
    return RunContext(
        run_id=run_id,
        snapshot=SessionSnapshot(session_id="session-1", owner_id="user-1", data={}),
        cancellation_token=threading.Event(),
    )


def _request(mode: str = "investigate", query: str = "inspect orders") -> QueryRequest:
    return QueryRequest(
        session_id="session-1",
        query=query,
        principal=Principal(subject="user-1"),
        mode=mode,
    )


def _result(
    context: RunContext,
    outcome: QueryOutcome,
    *,
    response: str = "legacy answer",
    error: str | None = None,
) -> QueryResult:
    return QueryResult(
        run_id=context.run_id,
        session_id=context.snapshot.session_id,
        outcome=outcome,
        response=response,
        intent="DATA",
        response_blocks=(),
        artifacts=(),
        evidence_id=None,
        error=None if error is None else MappingProxyType({"message": error}),
        legacy_payload=MappingProxyType({"status": "success", "response": response}),
    )


class RecordingExecutor:
    def __init__(self, payload: Mapping[str, Any]) -> None:
        self.payload = payload
        self.calls: list[tuple[QueryRequest, RunContext, object]] = []
        self.event_payload: Mapping[str, Any] = {"message": "legacy work"}

    def execute(self, request, context, emit):
        self.calls.append((request, context, emit))
        emit("status", self.event_payload)
        return self.payload


@pytest.mark.parametrize("mode", ["auto", "ask"])
def test_non_investigate_requests_bypass_harness_without_creating_a_run(mode: str) -> None:
    payload = {"status": "success", "response": "legacy"}
    delegate = RecordingExecutor(payload)
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(delegate, journal=journal)
    request = _request(mode)
    context = _context(f"{mode}-run")
    emitted: list[tuple[str, Mapping[str, Any]]] = []

    def emit(kind: str, data: Mapping[str, Any]) -> None:
        emitted.append((kind, data))

    result = executor.execute(request, context, emit)
    executor.finalize(request, context, _result(context, QueryOutcome.SUCCEEDED), emit)

    assert result is payload
    assert len(delegate.calls) == 1
    delegated_request, delegated_context, delegated_emit = delegate.calls[0]
    assert delegated_request is request
    assert delegated_context is context
    assert delegated_emit is emit
    assert emitted == [("status", delegate.event_payload)]
    with pytest.raises(RunNotFoundError):
        journal.snapshot(context.run_id)


def test_blank_investigation_query_preserves_legacy_behavior_without_a_harness_run() -> None:
    payload = {"status": "error", "error": "query is required"}
    delegate = RecordingExecutor(payload)
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(delegate, journal=journal)
    request = _request(query="   ")
    context = _context("blank-run")

    assert executor.execute(request, context, lambda *_: None) is payload
    executor.finalize(request, context, _result(context, QueryOutcome.FAILED), lambda *_: None)
    assert delegate.calls[0][0] is request
    with pytest.raises(RunNotFoundError):
        journal.snapshot(context.run_id)


@pytest.mark.parametrize(
    ("outcome", "expected_phase"),
    [
        (QueryOutcome.SUCCEEDED, RunPhase.COMPLETED),
        (QueryOutcome.WAITING_INPUT, RunPhase.WAITING_INPUT),
        (QueryOutcome.FAILED, RunPhase.FAILED),
        (QueryOutcome.CANCELLED, RunPhase.CANCELLED),
        (QueryOutcome.TIMED_OUT, RunPhase.CANCELLED),
    ],
)
def test_execute_only_creates_orient_then_finalizer_drives_terminal_state(
    outcome: QueryOutcome,
    expected_phase: RunPhase,
) -> None:
    payload = {"status": "success", "response": "legacy answer"}
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor(payload), journal=journal)
    context = _context(f"{outcome.value}-run")
    emitted: list[tuple[str, Mapping[str, Any]]] = []

    assert executor.execute(_request(), context, lambda kind, data: emitted.append((kind, data))) is payload
    assert journal.snapshot(context.run_id).phase is RunPhase.ORIENT
    executor.finalize(
        _request(),
        context,
        _result(context, outcome, error="legacy failed"),
        lambda kind, data: emitted.append((kind, data)),
    )

    state = journal.snapshot(context.run_id)
    assert state.phase is expected_phase
    if outcome in {QueryOutcome.CANCELLED, QueryOutcome.TIMED_OUT}:
        assert state.actions == ()
        assert state.observations == ()
    else:
        assert len(state.actions) == len(state.observations) == 1
    traces = [data for kind, data in emitted if kind == "agent_trace"]
    assert traces
    assert all(str(trace["message"]).strip() for trace in traces)
    assert all(trace["level"] in {"info", "warning", "error"} for trace in traces)


def test_same_finalization_is_idempotent_and_conflicting_outcome_is_rejected() -> None:
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor({"status": "success"}), journal=journal)
    request = _request()
    context = _context("idempotent-run")
    executor.execute(request, context, lambda *_: None)
    succeeded = _result(context, QueryOutcome.SUCCEEDED)

    executor.finalize(request, context, succeeded, lambda *_: None)
    event_count = len(journal.events(context.run_id))
    executor.finalize(request, context, succeeded, lambda *_: None)

    assert len(journal.events(context.run_id)) == event_count
    with pytest.raises(HarnessFinalizationConflictError):
        executor.finalize(
            request,
            context,
            _result(context, QueryOutcome.WAITING_INPUT),
            lambda *_: None,
        )
    assert journal.snapshot(context.run_id).phase is RunPhase.COMPLETED


def test_finalizer_rejects_mismatched_runtime_identity_without_changing_state() -> None:
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor({"status": "success"}), journal=journal)
    request = _request()
    context = _context("identity-run")
    executor.execute(request, context, lambda *_: None)
    mismatched = QueryResult(
        run_id="other-run",
        session_id=context.snapshot.session_id,
        outcome=QueryOutcome.SUCCEEDED,
        response="wrong result",
        intent=None,
        response_blocks=(),
        artifacts=(),
        evidence_id=None,
        error=None,
        legacy_payload=MappingProxyType({"status": "success"}),
    )

    with pytest.raises(HarnessFinalizationConflictError, match="same run and session"):
        executor.finalize(request, context, mismatched, lambda *_: None)

    assert journal.snapshot(context.run_id).phase is RunPhase.ORIENT


def test_finalize_requires_runtime_prepare_before_execution() -> None:
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor({"status": "success"}), journal=journal)
    request = _request()
    context = _context("unprepared-run")

    with pytest.raises(HarnessFinalizationConflictError, match="was not prepared"):
        executor.finalize(
            request,
            context,
            _result(context, QueryOutcome.TIMED_OUT),
            lambda *_: None,
        )


def test_capacity_exhaustion_degrades_to_the_same_legacy_delegate_call() -> None:
    journal = InMemoryRunJournal(max_runs=1)
    journal.create(
        HarnessKernel().start(
            run_id="active-run",
            task_kind=TaskKind.INVESTIGATION,
            objective=Objective("occupy only journal slot"),
            budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
        )
    )
    payload = {"status": "success", "response": "legacy fallback"}
    delegate = RecordingExecutor(payload)
    executor = HarnessQueryExecutor(delegate, journal=journal)
    request = _request()
    context = _context("capacity-run")
    emitted: list[tuple[str, Mapping[str, Any]]] = []

    def emit(kind: str, data: Mapping[str, Any]) -> None:
        emitted.append((kind, data))

    assert executor.execute(request, context, emit) is payload
    executor.finalize(request, context, _result(context, QueryOutcome.SUCCEEDED), emit)
    assert delegate.calls[0][0] is request
    assert delegate.calls[0][1] is context
    assert delegate.calls[0][2] is emit
    assert emitted == [("status", delegate.event_payload)]
    with pytest.raises(RunNotFoundError):
        journal.snapshot(context.run_id)


def test_capacity_fallback_delegates_outside_lifecycle_lock_and_finalize_consumes_marker() -> None:
    journal = InMemoryRunJournal(max_runs=1)
    journal.create(
        HarnessKernel().start(
            run_id="active-run",
            task_kind=TaskKind.INVESTIGATION,
            objective=Objective("occupy only journal slot"),
            budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
        )
    )
    delegate_started = threading.Event()
    release_delegate = threading.Event()

    class BlockingExecutor:
        def execute(self, request, context, emit):
            delegate_started.set()
            release_delegate.wait(timeout=2)
            return {"status": "success"}

    executor = HarnessQueryExecutor(BlockingExecutor(), journal=journal)
    request = _request()
    context = _context("capacity-lock-run")
    with ThreadPoolExecutor(max_workers=2) as pool:
        execution = pool.submit(executor.execute, request, context, lambda *_: None)
        assert delegate_started.wait(timeout=1)
        finalization = pool.submit(
            executor.finalize,
            request,
            context,
            _result(context, QueryOutcome.SUCCEEDED),
            lambda *_: None,
        )
        finalization.result(timeout=1)
        release_delegate.set()
        assert execution.result(timeout=1) == {"status": "success"}


def test_partial_success_finalization_can_be_retried_without_duplicate_observation() -> None:
    class FailSecondCommitOnceJournal(InMemoryRunJournal):
        def __init__(self) -> None:
            super().__init__()
            self.commits = 0
            self.failed = False

        def commit(self, expected_revision, update):
            self.commits += 1
            if self.commits == 2 and not self.failed:
                self.failed = True
                raise RuntimeError("terminal commit failed")
            return super().commit(expected_revision, update)

    journal = FailSecondCommitOnceJournal()
    executor = HarnessQueryExecutor(RecordingExecutor({"status": "success"}), journal=journal)
    request = _request()
    context = _context("retry-finalization-run")
    result = _result(context, QueryOutcome.SUCCEEDED)
    executor.execute(request, context, lambda *_: None)

    with pytest.raises(RuntimeError, match="terminal commit failed"):
        executor.finalize(request, context, result, lambda *_: None)
    assert journal.snapshot(context.run_id).phase is RunPhase.SYNTHESIZE

    executor.finalize(request, context, result, lambda *_: None)

    state = journal.snapshot(context.run_id)
    assert state.phase is RunPhase.COMPLETED
    assert len(state.actions) == len(state.observations) == 1


def test_trace_callback_failures_do_not_change_the_delegate_result_or_final_state() -> None:
    payload = {"status": "success", "response": "legacy answer"}
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor(payload), journal=journal)
    context = _context("trace-run")

    def emit(kind: str, data: Mapping[str, Any]) -> None:
        if kind == "agent_trace":
            raise RuntimeError("trace sink unavailable")

    assert executor.execute(_request(), context, emit) is payload
    executor.finalize(_request(), context, _result(context, QueryOutcome.SUCCEEDED), emit)
    assert journal.snapshot(context.run_id).phase is RunPhase.COMPLETED


@pytest.mark.asyncio
async def test_query_runtime_finalizes_harness_before_its_terminal_event() -> None:
    payload = {"status": "success", "response": "runtime answer", "intent": "DATA"}
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(RecordingExecutor(payload), journal=journal)

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        return SessionSnapshot(session_id=session_id, owner_id=principal.subject, data={})

    runtime = QueryRuntime(authorize=authorize, executor=executor)
    run = await runtime.start(_request())
    events = [event async for event in run.events()]
    result = await run.result()

    assert result.outcome is QueryOutcome.SUCCEEDED
    assert result.legacy_payload == payload
    terminal_index = next(index for index, event in enumerate(events) if event.kind == "run.completed")
    trace_indexes = [index for index, event in enumerate(events) if event.kind == "trace.recorded"]
    assert trace_indexes and max(trace_indexes) < terminal_index
    assert journal.snapshot(run.run_id).phase is RunPhase.COMPLETED


@pytest.mark.asyncio
async def test_runtime_prepares_harness_before_zero_timeout_and_reconciles_in_background() -> None:
    journal = InMemoryRunJournal()
    executor = HarnessQueryExecutor(
        RecordingExecutor({"status": "success", "response": "late result"}),
        journal=journal,
    )

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        return SessionSnapshot(session_id=session_id, owner_id=principal.subject, data={})

    runtime = QueryRuntime(authorize=authorize, executor=executor, timeout_seconds=0.0)
    run = await runtime.start(_request())
    result = await asyncio.wait_for(run.result(), timeout=1)
    assert result.outcome is QueryOutcome.TIMED_OUT

    for _ in range(100):
        try:
            state = journal.snapshot(run.run_id)
        except RunNotFoundError:
            await asyncio.sleep(0.01)
            continue
        if state.phase is RunPhase.CANCELLED:
            break
        await asyncio.sleep(0.01)
    else:
        pytest.fail("pending timeout finalization was not applied after Harness create")

    assert state.actions == ()
    assert state.observations == ()
