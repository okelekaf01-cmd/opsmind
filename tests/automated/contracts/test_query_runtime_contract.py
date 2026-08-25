from __future__ import annotations

import asyncio
import threading
from collections.abc import Mapping
from typing import Any

import pytest

from src.runtime import (
    CancelQuery,
    LegacyQueryExecutor,
    Principal,
    QueryAuthorizationError,
    QueryConflictError,
    QueryOutcome,
    QueryRequest,
    QueryRuntime,
    SessionSnapshot,
)


class SuccessfulExecutor:
    def execute(self, request, context, emit):
        emit("status", {"message": "working"})
        return {
            "status": "success",
            "intent": "DATA",
            "response": f"answer: {request.query}",
            "response_blocks": [{"type": "paragraph", "text": "answer"}],
        }


class BlockingExecutor:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()

    def execute(self, request, context, emit):
        self.started.set()
        assert self.release.wait(timeout=2), "test did not release executor"
        return {"status": "success", "response": request.query}


class CountingExecutor(SuccessfulExecutor):
    def __init__(self) -> None:
        self.calls = 0

    def execute(self, request, context, emit):
        self.calls += 1
        return super().execute(request, context, emit)


class CancellableExecutor:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancel_seen = threading.Event()
        self.release = threading.Event()

    def execute(self, request, context, emit):
        self.started.set()
        assert context.cancellation_token.wait(timeout=2), "cancel signal was not delivered"
        self.cancel_seen.set()
        assert self.release.wait(timeout=2), "test did not release cancelled worker"
        return {"status": "success", "response": "partial result"}


class TimeoutExecutor:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancel_seen = threading.Event()
        self.release = threading.Event()

    def execute(self, request, context, emit):
        self.started.set()
        if self.release.is_set():
            return {"status": "success", "response": "next success"}
        if context.cancellation_token.wait(timeout=2):
            self.cancel_seen.set()
        assert self.release.wait(timeout=2), "test did not release timed-out worker"
        return {"status": "success", "response": "late success"}


class EventExecutor:
    def execute(self, request, context, emit):
        emit("intent", {"primary": "DATA"})
        emit("tool", {"name": "db_execute_sql", "status": "running"})
        emit("tool", {"name": "db_execute_sql", "status": "done"})
        emit("token", {"content": "42"})
        emit("charts", {"files": [{"filename": "chart.html"}]})
        return {"status": "success", "response": "42", "intent": "DATA"}


class BurstEventExecutor:
    def execute(self, request, context, emit):
        for index in range(20):
            emit("token", {"content": str(index)})
        return {"status": "success", "response": "complete"}


class RecordingLegacyCore:
    def __init__(self) -> None:
        self.calls = []

    def _process_query_legacy(
        self,
        query,
        session_id=None,
        status_callback=None,
        user_id=None,
        model_preset="fast",
        cancel_event=None,
    ):
        self.calls.append(
            {
                "query": query,
                "session_id": session_id,
                "user_id": user_id,
                "model_preset": model_preset,
                "cancel_event": cancel_event,
            }
        )
        status_callback("status", {"message": "legacy working"})
        return {
            "status": "success",
            "intent": "SCHEMA",
            "response": "legacy answer",
            "response_streamed": True,
        }


class ConcurrentLegacyCore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self.first_started = threading.Event()
        self.release_first = threading.Event()

    def _process_query_legacy(self, query, **kwargs):
        with self._lock:
            self.calls += 1
            call_number = self.calls
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if call_number == 1:
                self.first_started.set()
                assert self.release_first.wait(timeout=2), "test did not release legacy core"
            return {"status": "success", "response": query}
        finally:
            with self._lock:
                self.active -= 1


class ScopedCoreCoordinator:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.barrier = threading.Barrier(2)
        self.scopes = []
        self.active = 0
        self.max_active = 0
        self.closed = 0

    def create_scope(self):
        scope = ScopedLegacyCore(self)
        self.scopes.append(scope)
        return scope


class ScopedLegacyCore:
    def __init__(self, coordinator: ScopedCoreCoordinator) -> None:
        self.coordinator = coordinator
        self.query = None

    def _process_query_legacy(self, query, **kwargs):
        with self.coordinator._lock:
            self.coordinator.active += 1
            self.coordinator.max_active = max(
                self.coordinator.max_active,
                self.coordinator.active,
            )
        try:
            self.query = query
            self.coordinator.barrier.wait(timeout=2)
            assert self.query == query
            return {"status": "success", "response": query}
        finally:
            with self.coordinator._lock:
                self.coordinator.active -= 1

    def close_query_scope(self) -> None:
        with self.coordinator._lock:
            self.coordinator.closed += 1


def _authorize(principal: Principal, session_id: str) -> SessionSnapshot:
    return SessionSnapshot(
        session_id=session_id,
        owner_id=principal.subject,
        data={"title": "Runtime contract"},
    )


@pytest.mark.asyncio
async def test_accepted_query_exposes_ordered_events_and_one_terminal_result() -> None:
    runtime = QueryRuntime(authorize=_authorize, executor=SuccessfulExecutor())

    run = await runtime.start(
        QueryRequest(
            session_id="session-1",
            query="revenue trend",
            principal=Principal(subject="user-1"),
        )
    )
    events = [event async for event in run.events()]
    result = await run.result()

    assert run.run_id
    assert {event.run_id for event in events} == {run.run_id}
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))
    assert [event.kind for event in events] == [
        "run.started",
        "status.changed",
        "run.completed",
    ]
    terminal_events = [event for event in events if event.kind.startswith("run.")][1:]
    assert len(terminal_events) == 1
    assert terminal_events[0].data["outcome"] == QueryOutcome.SUCCEEDED.value
    assert result.run_id == run.run_id
    assert result.outcome is QueryOutcome.SUCCEEDED
    assert result.response == "answer: revenue trend"
    assert result.intent == "DATA"
    assert isinstance(result.legacy_payload, Mapping)
    assert result.legacy_payload["status"] == "success"


@pytest.mark.asyncio
async def test_same_session_is_busy_until_its_worker_exits() -> None:
    executor = BlockingExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor)
    request = QueryRequest(
        session_id="session-busy",
        query="first",
        principal=Principal(subject="user-1"),
    )

    first_run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    with pytest.raises(QueryConflictError):
        await runtime.start(request)

    executor.release.set()
    assert (await first_run.result()).outcome is QueryOutcome.SUCCEEDED

    next_run = await runtime.start(request)
    assert (await next_run.result()).outcome is QueryOutcome.SUCCEEDED


@pytest.mark.asyncio
async def test_authorization_failure_has_no_executor_or_run_side_effects() -> None:
    executor = CountingExecutor()
    allowed = False

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        if not allowed:
            raise QueryAuthorizationError("会话不存在")
        return _authorize(principal, session_id)

    runtime = QueryRuntime(authorize=authorize, executor=executor)
    request = QueryRequest(
        session_id="private-session",
        query="private query",
        principal=Principal(subject="user-2"),
    )

    with pytest.raises(QueryAuthorizationError):
        await runtime.start(request)
    assert executor.calls == 0

    allowed = True
    run = await runtime.start(request)
    events = [event async for event in run.events()]
    assert executor.calls == 1
    assert events[0].sequence == 1
    assert events[0].kind == "run.started"


@pytest.mark.asyncio
async def test_cancel_keeps_session_busy_until_target_worker_exits() -> None:
    executor = CancellableExecutor()

    def authorize(principal: Principal, session_id: str) -> SessionSnapshot:
        if principal.subject != "owner":
            raise QueryAuthorizationError("会话不存在")
        return SessionSnapshot(session_id=session_id, owner_id="owner", data={})

    runtime = QueryRuntime(authorize=authorize, executor=executor)
    request = QueryRequest(
        session_id="cancel-session",
        query="long investigation",
        principal=Principal(subject="owner"),
    )
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    with pytest.raises(QueryAuthorizationError):
        await runtime.cancel(
            CancelQuery(
                principal=Principal(subject="intruder"),
                session_id=request.session_id,
                run_id=run.run_id,
            )
        )

    assert await runtime.cancel(
        CancelQuery(
            principal=request.principal,
            session_id=request.session_id,
            run_id=run.run_id,
        )
    )
    assert await asyncio.to_thread(executor.cancel_seen.wait, 1)

    with pytest.raises(QueryConflictError):
        await runtime.start(request)

    executor.release.set()
    events = [event async for event in run.events()]
    result = await run.result()

    assert result.outcome is QueryOutcome.CANCELLED
    assert events[-1].kind == "run.cancelled"
    assert events[-1].data["outcome"] == QueryOutcome.CANCELLED.value


@pytest.mark.asyncio
async def test_timeout_is_terminal_but_lease_waits_for_late_worker_exit() -> None:
    executor = TimeoutExecutor()
    runtime = QueryRuntime(
        authorize=_authorize,
        executor=executor,
        timeout_seconds=0.05,
    )
    request = QueryRequest(
        session_id="timeout-session",
        query="slow query",
        principal=Principal(subject="user-1"),
    )
    run = await runtime.start(request)
    assert await asyncio.to_thread(executor.started.wait, 1)

    result = await asyncio.wait_for(run.result(), timeout=1)
    events = [event async for event in run.events()]

    assert result.outcome is QueryOutcome.TIMED_OUT
    assert events[-1].kind == "run.timed_out"
    assert await asyncio.to_thread(executor.cancel_seen.wait, 1)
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
    assert (await run.result()).outcome is QueryOutcome.TIMED_OUT


@pytest.mark.asyncio
async def test_legacy_callbacks_become_semantic_events_without_losing_payload() -> None:
    runtime = QueryRuntime(authorize=_authorize, executor=EventExecutor())
    run = await runtime.start(
        QueryRequest(
            session_id="event-session",
            query="show revenue",
            principal=Principal(subject="user-1"),
        )
    )

    events = [event async for event in run.events()]

    assert [event.kind for event in events] == [
        "run.started",
        "route.decided",
        "tool.started",
        "tool.completed",
        "text.delta",
        "artifact.created",
        "run.completed",
    ]
    callback_events = events[1:-1]
    assert [event.data["_legacy_event"] for event in callback_events] == [
        "intent",
        "tool",
        "tool",
        "token",
        "charts",
    ]
    assert callback_events[1].data["name"] == "db_execute_sql"
    assert callback_events[3].data["content"] == "42"


@pytest.mark.asyncio
async def test_slow_event_consumer_has_a_bounded_buffer_and_keeps_terminal() -> None:
    runtime = QueryRuntime(
        authorize=_authorize,
        executor=BurstEventExecutor(),
        event_buffer_size=4,
    )
    run = await runtime.start(
        QueryRequest(
            session_id="buffered-session",
            query="stream many events",
            principal=Principal(subject="user-1"),
        )
    )

    result = await run.result()
    events = [event async for event in run.events()]

    assert result.outcome is QueryOutcome.SUCCEEDED
    assert len(events) <= 4
    assert events[-1].kind == "run.completed"
    assert [event.sequence for event in events] == sorted(
        event.sequence for event in events
    )


@pytest.mark.asyncio
async def test_legacy_executor_preserves_existing_core_call_contract() -> None:
    core = RecordingLegacyCore()
    runtime = QueryRuntime(
        authorize=_authorize,
        executor=LegacyQueryExecutor(core),
    )
    request = QueryRequest(
        session_id="legacy-session",
        query="describe orders",
        principal=Principal(subject="legacy-user"),
        model_preset="deep",
    )

    run = await runtime.start(request)
    events = [event async for event in run.events()]
    result = await run.result()

    assert len(core.calls) == 1
    assert core.calls[0]["query"] == "describe orders"
    assert core.calls[0]["session_id"] == "legacy-session"
    assert core.calls[0]["user_id"] == "legacy-user"
    assert core.calls[0]["model_preset"] == "deep"
    assert core.calls[0]["cancel_event"] is not None
    assert events[1].kind == "status.changed"
    assert events[1].data["message"] == "legacy working"
    assert result.outcome is QueryOutcome.SUCCEEDED
    assert result.response == "legacy answer"
    assert result.legacy_payload["response_streamed"] is True


@pytest.mark.asyncio
async def test_legacy_executor_serializes_different_sessions_during_migration() -> None:
    core = ConcurrentLegacyCore()
    runtime = QueryRuntime(
        authorize=_authorize,
        executor=LegacyQueryExecutor(core),
    )
    first = await runtime.start(
        QueryRequest(
            session_id="legacy-a",
            query="first",
            principal=Principal(subject="user-a"),
        )
    )
    assert await asyncio.to_thread(core.first_started.wait, 1)

    second = await runtime.start(
        QueryRequest(
            session_id="legacy-b",
            query="second",
            principal=Principal(subject="user-b"),
        )
    )
    await asyncio.sleep(0.05)

    assert core.calls == 1
    core.release_first.set()
    first_result, second_result = await asyncio.gather(first.result(), second.result())

    assert first_result.outcome is QueryOutcome.SUCCEEDED
    assert second_result.outcome is QueryOutcome.SUCCEEDED
    assert core.calls == 2
    assert core.max_active == 1


@pytest.mark.asyncio
async def test_scoped_legacy_executor_overlaps_sessions_without_state_leaks() -> None:
    coordinator = ScopedCoreCoordinator()
    runtime = QueryRuntime(
        authorize=_authorize,
        executor=LegacyQueryExecutor(scope_factory=coordinator.create_scope),
    )

    first = await runtime.start(
        QueryRequest(
            session_id="scoped-a",
            query="first",
            principal=Principal(subject="user-a"),
        )
    )
    second = await runtime.start(
        QueryRequest(
            session_id="scoped-b",
            query="second",
            principal=Principal(subject="user-b"),
        )
    )
    first_result, second_result = await asyncio.gather(first.result(), second.result())

    assert first_result.response == "first"
    assert second_result.response == "second"
    assert coordinator.max_active == 2
    assert len(coordinator.scopes) == 2
    assert coordinator.scopes[0] is not coordinator.scopes[1]
    assert coordinator.closed == 2
