from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from typing import Any

import pytest

from src.runtime import (
    CancelQuery,
    Principal,
    QueryConflictError,
    QueryFinalizer,
    QueryOutcome,
    QueryPreparer,
    QueryRequest,
    QueryRuntime,
    SessionSnapshot,
)
from src.runtime.query_runtime import PublicationReceipt, WorkspaceOperation


def _authorize(principal: Principal, session_id: str) -> SessionSnapshot:
    return SessionSnapshot(session_id=session_id, owner_id=principal.subject, data={})


def _request(session_id: str = "session-1") -> QueryRequest:
    return QueryRequest(
        session_id=session_id,
        query="inspect revenue",
        principal=Principal(subject="user-1"),
    )


class RecordingFinalizerExecutor:
    def __init__(self, payload: Mapping[str, Any]) -> None:
        self.payload = payload
        self.finalized: list[QueryOutcome] = []
        self.finalized_event = threading.Event()

    def execute(self, request, context, emit):
        emit("status", {"message": "legacy working"})
        return self.payload

    def finalize(self, request, context, result, emit) -> None:
        self.finalized.append(result.outcome)
        emit("agent_trace", {"message": "finalizer complete"})
        self.finalized_event.set()


class BlockingExecutor(RecordingFinalizerExecutor):
    def __init__(self) -> None:
        super().__init__({"status": "success", "response": "late"})
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancel_seen = threading.Event()

    def execute(self, request, context, emit):
        self.started.set()
        assert context.cancellation_token.wait(timeout=2)
        self.cancel_seen.set()
        assert self.release.wait(timeout=2)
        return self.payload


class ClaimControlledExecutor(RecordingFinalizerExecutor):
    def __init__(self) -> None:
        super().__init__({"status": "success", "response": "done"})
        self.release = threading.Event()
        self.returning = threading.Event()

    def execute(self, request, context, emit):
        assert self.release.wait(timeout=2)
        self.returning.set()
        return self.payload


class ExplodingFinalizerExecutor(RecordingFinalizerExecutor):
    def finalize(self, request, context, result, emit) -> None:
        self.finalized.append(result.outcome)
        raise RuntimeError("finalizer unavailable")


class ExplodingExecutor(RecordingFinalizerExecutor):
    def execute(self, request, context, emit):
        raise RuntimeError("legacy execution failed")


class BlockingFinalizerExecutor(RecordingFinalizerExecutor):
    def __init__(self) -> None:
        super().__init__({"status": "success", "response": "done"})
        self.finalizer_started = threading.Event()
        self.release_finalizer = threading.Event()

    def finalize(self, request, context, result, emit) -> None:
        self.finalizer_started.set()
        assert self.release_finalizer.wait(timeout=2)
        super().finalize(request, context, result, emit)


class TimeoutExecutor(BlockingExecutor):
    def execute(self, request, context, emit):
        self.started.set()
        if self.release.is_set():
            return {"status": "success", "response": "next success"}
        assert context.cancellation_token.wait(timeout=2)
        self.cancel_seen.set()
        assert self.release.wait(timeout=2)
        return self.payload


class BlockingTimeoutFinalizerExecutor(TimeoutExecutor):
    def __init__(self) -> None:
        super().__init__()
        self.finalizer_started = threading.Event()
        self.release_finalizer = threading.Event()

    def finalize(self, request, context, result, emit) -> None:
        self.finalizer_started.set()
        assert self.release_finalizer.wait(timeout=2)
        super().finalize(request, context, result, emit)


class LateEmittingExecutor(TimeoutExecutor):
    def __init__(self) -> None:
        super().__init__()
        self.late_emit_attempted = threading.Event()

    def execute(self, request, context, emit):
        self.started.set()
        assert context.cancellation_token.wait(timeout=2)
        emit("token", {"content": "late token"})
        self.late_emit_attempted.set()
        assert self.release.wait(timeout=2)
        return self.payload


class PreparingExecutor(RecordingFinalizerExecutor):
    def __init__(self) -> None:
        super().__init__({"status": "success", "response": "done"})
        self.prepared_run_ids: list[str] = []

    def prepare(self, request, context, emit) -> None:
        self.prepared_run_ids.append(context.run_id)
        emit("agent_trace", {"message": "prepared"})


@pytest.mark.asyncio
@pytest.mark.parametrize("publication", ["success", "failure", "missing", "exception"])
async def test_workspace_terminal_requires_durable_publication(publication):
    class PublishingExecutor(RecordingFinalizerExecutor):
        def finalize(self, request, context, result, emit):
            if publication == "exception":
                raise OSError("private filesystem detail")
            if publication == "missing":
                return None
            return PublicationReceipt(publication == "success", {"result_id": "saved-result"})
    executor = PublishingExecutor({"status":"success", "response":"computed"})
    runtime = QueryRuntime(authorize=_authorize,executor=executor)
    request = QueryRequest(session_id="publication",query="read",principal=Principal("user-1"),
                           workspace=WorkspaceOperation("query","operation-1"))
    run = await runtime.start(request)
    result = await run.result()
    events = [event async for event in run.events()]
    if publication == "success":
        assert result.outcome is QueryOutcome.SUCCEEDED
        assert result.legacy_payload["workspace"]["result_id"] == "saved-result"
    else:
        assert result.outcome is QueryOutcome.FAILED
        assert "private" not in str(result.error)
    assert len([e for e in events if e.kind in {"run.completed","run.failed"}]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("payload", "outcome"),
    [
        ({"status": "success", "response": "ok"}, QueryOutcome.SUCCEEDED),
        ({"status": "waiting", "response": "need file"}, QueryOutcome.WAITING_INPUT),
        ({"status": "error", "error": "legacy failed"}, QueryOutcome.FAILED),
    ],
)
async def test_finalizer_receives_authoritative_normal_outcomes(payload, outcome) -> None:
    executor = RecordingFinalizerExecutor(payload)
    runtime = QueryRuntime(authorize=_authorize, executor=executor)

    result = await (await runtime.start(_request())).result()

    assert result.outcome is outcome
    assert executor.finalized == [outcome]


@pytest.mark.asyncio
async def test_executor_failure_is_finalized_as_failed() -> None:
    executor = ExplodingExecutor({"status": "success"})
    runtime = QueryRuntime(authorize=_authorize, executor=executor)

    result = await (await runtime.start(_request())).result()

    assert result.outcome is QueryOutcome.FAILED
    assert result.error == {"message": "legacy execution failed"}
    assert executor.finalized == [QueryOutcome.FAILED]


@pytest.mark.asyncio
async def test_cancel_claims_cancelled_result_and_finalizer_before_terminal_event() -> None:
    executor = BlockingExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor)
    request = _request("cancel-session")
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    assert await runtime.cancel(CancelQuery(request.principal, request.session_id, run.run_id))
    executor.release.set()
    events = [event async for event in run.events()]
    result = await run.result()

    assert result.outcome is QueryOutcome.CANCELLED
    assert executor.finalized == [QueryOutcome.CANCELLED]
    assert [event.kind for event in events][-2:] == ["trace.recorded", "run.cancelled"]


@pytest.mark.asyncio
async def test_cancel_is_rejected_after_normal_completion_claim() -> None:
    executor = ClaimControlledExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor)
    request = _request("claim-session")
    run = await runtime.start(request)

    executor.release.set()
    assert await asyncio.to_thread(executor.returning.wait, 1)
    await asyncio.sleep(0)
    while not executor.finalized_event.is_set():
        await asyncio.sleep(0)

    assert not await runtime.cancel(CancelQuery(request.principal, request.session_id, run.run_id))
    assert (await run.result()).outcome is QueryOutcome.SUCCEEDED


@pytest.mark.asyncio
async def test_normal_finalizer_keeps_session_lease_while_cancel_is_closed() -> None:
    executor = BlockingFinalizerExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor)
    request = _request("finalizer-lease-session")
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.finalizer_started.wait, 1)

    assert not await runtime.cancel(CancelQuery(request.principal, request.session_id, run.run_id))
    with pytest.raises(QueryConflictError):
        await runtime.start(request)

    executor.release_finalizer.set()
    assert (await run.result()).outcome is QueryOutcome.SUCCEEDED


@pytest.mark.asyncio
async def test_timeout_returns_before_background_finalize_and_keeps_lease_until_worker_exits() -> None:
    executor = TimeoutExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor, timeout_seconds=0.05)
    request = _request("timeout-session")
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    result = await asyncio.wait_for(run.result(), timeout=1)
    events = [event async for event in run.events()]

    assert result.outcome is QueryOutcome.TIMED_OUT
    assert await asyncio.to_thread(executor.finalized_event.wait, 1)
    assert executor.finalized == [QueryOutcome.TIMED_OUT]
    assert events[-1].kind == "run.timed_out"
    assert not await runtime.cancel(CancelQuery(request.principal, request.session_id, run.run_id))
    with pytest.raises(QueryConflictError):
        await runtime.start(request)

    executor.release.set()
    for _ in range(100):
        try:
            next_run = await runtime.start(request)
            break
        except QueryConflictError:
            await asyncio.sleep(0.01)
    else:
        pytest.fail("session lease was not released after the worker exited")
    assert (await next_run.result()).outcome is QueryOutcome.SUCCEEDED


@pytest.mark.asyncio
async def test_accepted_cancel_wins_when_worker_remains_blocked_past_deadline() -> None:
    executor = TimeoutExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor, timeout_seconds=0.05)
    request = _request("cancel-before-timeout-session")
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    assert await runtime.cancel(CancelQuery(request.principal, request.session_id, run.run_id))
    result = await asyncio.wait_for(run.result(), timeout=1)
    events = [event async for event in run.events()]

    assert result.outcome is QueryOutcome.CANCELLED
    assert events[-1].kind == "run.cancelled"
    assert await asyncio.to_thread(executor.finalized_event.wait, 1)
    assert executor.finalized == [QueryOutcome.CANCELLED]
    executor.release.set()


@pytest.mark.asyncio
async def test_blocking_timeout_finalizer_does_not_delay_authoritative_result() -> None:
    executor = BlockingTimeoutFinalizerExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor, timeout_seconds=0.05)
    run = await runtime.start(_request("blocking-timeout-finalizer-session"))
    assert await asyncio.to_thread(executor.started.wait, 1)

    result = await asyncio.wait_for(run.result(), timeout=0.5)

    assert result.outcome is QueryOutcome.TIMED_OUT
    assert await asyncio.to_thread(executor.finalizer_started.wait, 1)
    assert executor.finalized == []
    executor.release_finalizer.set()
    executor.release.set()
    assert await asyncio.to_thread(executor.finalized_event.wait, 1)


@pytest.mark.asyncio
async def test_worker_events_are_dropped_after_timeout_claim() -> None:
    executor = LateEmittingExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor, timeout_seconds=0.05)
    run = await runtime.start(_request("late-event-session"))
    assert await asyncio.to_thread(executor.started.wait, 1)

    result = await asyncio.wait_for(run.result(), timeout=1)
    events = [event async for event in run.events()]
    assert await asyncio.to_thread(executor.late_emit_attempted.wait, 1)

    assert result.outcome is QueryOutcome.TIMED_OUT
    assert "text.delta" not in [event.kind for event in events]
    assert events[-1].kind == "run.timed_out"
    executor.release.set()


@pytest.mark.asyncio
async def test_preparer_runs_before_execution_and_timeout_clock() -> None:
    executor = PreparingExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor, timeout_seconds=0.0)
    run = await runtime.start(_request("prepare-session"))
    events = [event async for event in run.events()]

    assert (await run.result()).outcome is QueryOutcome.TIMED_OUT
    assert executor.prepared_run_ids == [run.run_id]
    assert [event.kind for event in events][:2] == ["run.started", "trace.recorded"]


@pytest.mark.asyncio
async def test_finalizer_failure_does_not_overwrite_authoritative_result(caplog) -> None:
    executor = ExplodingFinalizerExecutor({"status": "success", "response": "ok"})
    runtime = QueryRuntime(authorize=_authorize, executor=executor)

    result = await (await runtime.start(_request())).result()

    assert result.outcome is QueryOutcome.SUCCEEDED
    assert executor.finalized == [QueryOutcome.SUCCEEDED]
    assert "Query finalizer failed" in caplog.text


def test_query_finalizer_is_runtime_checkable() -> None:
    assert isinstance(RecordingFinalizerExecutor({"status": "success"}), QueryFinalizer)


def test_query_preparer_is_runtime_checkable() -> None:
    assert isinstance(PreparingExecutor(), QueryPreparer)
