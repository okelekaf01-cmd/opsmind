"""In-process execution boundary for one OpsMind query at a time."""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType
from typing import Any, Literal, Protocol, runtime_checkable


_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Principal:
    subject: str
    kind: Literal["user", "service", "legacy"] = "user"


@dataclass(frozen=True, slots=True)
class WorkspaceOperation:
    kind: Literal["query", "proposal", "chart", "dashboard"]
    operation_id: str

    def __post_init__(self) -> None:
        if self.kind not in {"query", "proposal", "chart", "dashboard"} or not self.operation_id:
            raise ValueError("invalid workspace operation")


@dataclass(frozen=True, slots=True)
class PublicationReceipt:
    """Opt-in durable publication outcome; never upgrades an execution outcome."""

    published: bool
    references: Mapping[str, Any] | None = None
    error: str = "工作成果保存失败，已保留原结果"


@dataclass(frozen=True, slots=True)
class QueryRequest:
    session_id: str
    query: str
    principal: Principal
    model_preset: Literal["fast", "deep", "pro"] = "fast"
    mode: Literal["auto", "ask", "investigate"] = "auto"
    analysis: Mapping[str, Any] | None = None
    workspace: WorkspaceOperation | None = None
    collaboration: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.collaboration is not None and (self.workspace is not None or self.analysis is not None):
            raise ValueError("collaboration, workspace and analysis are mutually exclusive")
        if self.workspace is not None and (not isinstance(self.workspace, WorkspaceOperation) or self.analysis is not None):
            raise ValueError("workspace and analysis operations are mutually exclusive")


@dataclass(frozen=True, slots=True)
class CancelQuery:
    principal: Principal
    session_id: str
    run_id: str | None = None


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    session_id: str
    owner_id: str
    data: Mapping[str, Any]


class QueryOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    WAITING_INPUT = "waiting_input"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    FAILED = "failed"


class QueryConflictError(RuntimeError):
    """The session already owns an executing run."""


class QueryAuthorizationError(PermissionError):
    """The principal cannot access the requested session or run."""


@dataclass(frozen=True, slots=True)
class QueryEvent:
    run_id: str
    session_id: str
    sequence: int
    kind: str
    data: Mapping[str, Any]
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class QueryResult:
    run_id: str
    session_id: str
    outcome: QueryOutcome
    response: str
    intent: str | None
    response_blocks: tuple[Mapping[str, Any], ...]
    artifacts: tuple[Mapping[str, Any], ...]
    evidence_id: str | None
    error: Mapping[str, Any] | None
    legacy_payload: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class RunContext:
    run_id: str
    snapshot: SessionSnapshot
    cancellation_token: threading.Event


class QueryExecutor(Protocol):
    def execute(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> Mapping[str, Any]: ...


@runtime_checkable
class QueryPreparer(Protocol):
    """Optional hook that prepares sidecar state before execution and timeout."""

    def prepare(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> None: ...


@runtime_checkable
class QueryFinalizer(Protocol):
    """Optional post-execution hook fed with Runtime's authoritative result."""

    def finalize(
        self,
        request: QueryRequest,
        context: RunContext,
        result: QueryResult,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> PublicationReceipt | None: ...


class QueryRun:
    def __init__(
        self,
        run_id: str,
        session_id: str,
        *,
        event_buffer_size: int,
    ) -> None:
        self._run_id = run_id
        self._session_id = session_id
        self._event_buffer_size = event_buffer_size
        self._events: asyncio.Queue[QueryEvent | None] = asyncio.Queue(
            maxsize=event_buffer_size + 1
        )
        self._result: asyncio.Future[QueryResult] = asyncio.get_running_loop().create_future()
        self._sequence = 0
        self._terminal = False
        self._worker_events_open = True
        self._cancellation_open = True
        self._cancellation_requested = False
        self._cancellation_token = threading.Event()
        self._driver: asyncio.Task[None] | None = None

    @property
    def run_id(self) -> str:
        return self._run_id

    async def events(self) -> AsyncIterator[QueryEvent]:
        while True:
            event = await self._events.get()
            if event is None:
                return
            yield event

    async def result(self) -> QueryResult:
        return await asyncio.shield(self._result)

    def _request_cancel(self) -> None:
        self._cancellation_requested = True
        self._cancellation_token.set()

    def _close_cancellation(self) -> bool:
        """Close cancellation acceptance and return the claimed cancellation state."""
        self._cancellation_open = False
        return self._cancellation_requested

    def _claim_timeout(self) -> bool:
        """Close worker output and return whether user cancellation already won."""
        self._cancellation_open = False
        self._worker_events_open = False
        self._cancellation_token.set()
        return self._cancellation_requested

    def _publish_worker(self, kind: str, data: Mapping[str, Any]) -> None:
        if not self._worker_events_open:
            return
        self._publish(kind, data)

    def _publish(self, kind: str, data: Mapping[str, Any]) -> None:
        if self._terminal:
            return
        self._sequence += 1
        event = QueryEvent(
            run_id=self._run_id,
            session_id=self._session_id,
            sequence=self._sequence,
            kind=kind,
            data=MappingProxyType(dict(data)),
            occurred_at=datetime.now(timezone.utc),
        )
        while self._events.qsize() >= self._event_buffer_size:
            self._events.get_nowait()
        self._events.put_nowait(event)

    def _finish(self, result: QueryResult) -> None:
        if self._terminal:
            return
        terminal_kind = {
            QueryOutcome.SUCCEEDED: "run.completed",
            QueryOutcome.WAITING_INPUT: "run.completed",
            QueryOutcome.CANCELLED: "run.cancelled",
            QueryOutcome.TIMED_OUT: "run.timed_out",
            QueryOutcome.FAILED: "run.failed",
        }[result.outcome]
        self._publish(
            terminal_kind,
            {
                "outcome": result.outcome.value,
                "response": result.response,
                "intent": result.intent,
            },
        )
        self._terminal = True
        self._result.set_result(result)
        self._events.put_nowait(None)


class QueryRuntime:
    def __init__(
        self,
        *,
        authorize: Callable[[Principal, str], SessionSnapshot],
        executor: QueryExecutor,
        timeout_seconds: float | None = None,
        event_buffer_size: int = 256,
    ) -> None:
        if event_buffer_size < 1:
            raise ValueError("event_buffer_size must be at least 1")
        self._authorize = authorize
        self._executor = executor
        self._timeout_seconds = timeout_seconds
        self._event_buffer_size = event_buffer_size
        self._active_runs: dict[str, QueryRun] = {}
        self._registry_lock = asyncio.Lock()
        self._background_finalizers: set[asyncio.Task[None]] = set()

    async def start(self, request: QueryRequest) -> QueryRun:
        snapshot = self._authorize(request.principal, request.session_id)
        if request.collaboration is not None and callable(getattr(self._executor,"preflight",None)):
            await asyncio.to_thread(self._executor.preflight,request,snapshot)
        async with self._registry_lock:
            if request.session_id in self._active_runs:
                raise QueryConflictError("当前会话仍在处理中，请稍后再试")
            run = QueryRun(
                uuid.uuid4().hex,
                request.session_id,
                event_buffer_size=self._event_buffer_size,
            )
            self._active_runs[request.session_id] = run

        context = RunContext(
            run_id=run.run_id,
            snapshot=snapshot,
            cancellation_token=run._cancellation_token,
        )
        run._publish("run.started", {"principal": request.principal.subject})
        run._driver = asyncio.create_task(self._drive(run, request, context))
        return run

    async def cancel(self, command: CancelQuery) -> bool:
        self._authorize(command.principal, command.session_id)
        async with self._registry_lock:
            run = self._active_runs.get(command.session_id)
            if run is None:
                return False
            if command.run_id is not None and command.run_id != run.run_id:
                return False
            if not run._cancellation_open:
                return False
            run._request_cancel()
            return True

    async def _drive(
        self,
        run: QueryRun,
        request: QueryRequest,
        context: RunContext,
    ) -> None:
        loop = asyncio.get_running_loop()

        def project(
            kind: str,
            data: Mapping[str, Any],
            publish: Callable[[str, Mapping[str, Any]], None],
        ) -> None:
            payload = dict(data)
            payload["_legacy_event"] = kind
            loop.call_soon_threadsafe(
                publish,
                self._map_legacy_event(kind, payload),
                payload,
            )

        def emit(kind: str, data: Mapping[str, Any]) -> None:
            project(kind, data, run._publish_worker)

        def lifecycle_emit(kind: str, data: Mapping[str, Any]) -> None:
            project(kind, data, run._publish)

        await self._prepare(request, context, lifecycle_emit)

        worker = asyncio.create_task(
            asyncio.to_thread(
                self._executor.execute,
                request,
                context,
                emit,
            )
        )
        timeout_seconds = min(self._timeout_seconds or 90,90) if (request.workspace is not None or request.collaboration is not None) else self._timeout_seconds
        if timeout_seconds is not None:
            done, _ = await asyncio.wait(
                {worker},
                timeout=max(0.0, timeout_seconds),
            )
            if not done:
                result = await self._claim_timeout_result(run)
                self._start_background_finalizer(
                    request,
                    context,
                    result,
                    lifecycle_emit,
                )
                run._finish(result)
                try:
                    await worker
                except Exception:  # noqa: BLE001
                    pass
                await self._release(request.session_id, run)
                return

        try:
            payload = await worker
            result = await self._claim_normal_result(run, payload)
        except Exception as exc:  # noqa: BLE001
            result = await self._claim_normal_result(
                run,
                {"status": "error", "error": str(exc)},
            )
        result = await self._finalize(request, context, result, lifecycle_emit)
        await self._release(request.session_id, run)
        run._finish(result)

    async def _claim_normal_result(
        self,
        run: QueryRun,
        payload: Mapping[str, Any],
    ) -> QueryResult:
        """Linearize normal completion against cancel() before exposing a result."""
        async with self._registry_lock:
            cancelled = run._close_cancellation()
            return self._build_result(
                run,
                payload,
                outcome_override=QueryOutcome.CANCELLED if cancelled else None,
            )

    async def _claim_timeout_result(self, run: QueryRun) -> QueryResult:
        """Claim timeout before the late worker can publish a competing outcome."""
        async with self._registry_lock:
            cancelled = run._claim_timeout()
            return self._build_result(
                run,
                {
                    "status": "error",
                    "error": "查询已取消" if cancelled else "查询执行超时",
                },
                outcome_override=(
                    QueryOutcome.CANCELLED if cancelled else QueryOutcome.TIMED_OUT
                ),
            )

    async def _prepare(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> None:
        if not isinstance(self._executor, QueryPreparer):
            return
        try:
            await asyncio.to_thread(
                self._executor.prepare,
                request,
                context,
                emit,
            )
        except Exception:  # noqa: BLE001
            _LOG.exception("Query preparer failed for run %s", context.run_id)
        finally:
            await asyncio.sleep(0)

    def _start_background_finalizer(
        self,
        request: QueryRequest,
        context: RunContext,
        result: QueryResult,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> None:
        task = asyncio.create_task(self._finalize(request, context, result, emit))
        self._background_finalizers.add(task)
        task.add_done_callback(self._background_finalizers.discard)

    async def _finalize(
        self,
        request: QueryRequest,
        context: RunContext,
        result: QueryResult,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> QueryResult:
        """Preserve legacy hooks, but require publication for workspace success."""
        receipt = None
        if not isinstance(self._executor, QueryFinalizer):
            if (request.workspace is not None or request.collaboration is not None) and result.outcome in {QueryOutcome.SUCCEEDED, QueryOutcome.WAITING_INPUT}:
                return self._publication_failed(result, receipt.error if isinstance(receipt,PublicationReceipt) else None)
            return result
        try:
            receipt = await asyncio.to_thread(
                self._executor.finalize,
                request,
                context,
                result,
                emit,
            )
        except Exception:  # noqa: BLE001
            _LOG.exception("Query finalizer failed for run %s", result.run_id)
        finally:
            # Finalizer callbacks are scheduled from its worker thread. Yield once so
            # they are published before the outer terminal event.
            await asyncio.sleep(0)
        if (request.workspace is not None or request.collaboration is not None) and result.outcome in {QueryOutcome.SUCCEEDED, QueryOutcome.WAITING_INPUT}:
            if not isinstance(receipt, PublicationReceipt) or not receipt.published:
                return self._publication_failed(result, receipt.error if isinstance(receipt,PublicationReceipt) else None)
            return replace(result, legacy_payload={**result.legacy_payload, "workspace": dict(receipt.references or {})})
        return result

    @staticmethod
    def _publication_failed(result: QueryResult, message: str | None = None) -> QueryResult:
        message = message or "工作成果保存失败，已保留原结果"
        return replace(result, outcome=QueryOutcome.FAILED, response="", artifacts=(), response_blocks=(),
                       error={"message": message}, legacy_payload={"status": "error", "error": message})

    async def _release(self, session_id: str, run: QueryRun) -> None:
        async with self._registry_lock:
            if self._active_runs.get(session_id) is run:
                self._active_runs.pop(session_id, None)

    @staticmethod
    def _map_legacy_event(kind: str, data: Mapping[str, Any]) -> str:
        if kind == "status":
            return "status.changed"
        if kind == "intent":
            return "route.decided"
        if kind == "tool":
            status = str(data.get("status") or "")
            if status == "running":
                return "tool.started"
            if status == "error":
                return "tool.failed"
            return "tool.completed"
        if kind == "token":
            return "text.delta"
        if kind == "preprocessing_issues":
            return "interaction.required"
        if kind in {"charts", "tables", "db_query_export"}:
            return "artifact.created"
        if kind == "response_blocks":
            return "response.blocks"
        if kind == "agent_trace":
            return "trace.recorded"
        return "legacy.event"

    @staticmethod
    def _build_result(
        run: QueryRun,
        payload: Mapping[str, Any],
        *,
        outcome_override: QueryOutcome | None = None,
    ) -> QueryResult:
        legacy = dict(payload)
        status = str(legacy.get("status") or "error")
        if outcome_override is not None:
            outcome = outcome_override
        elif status == "success":
            outcome = QueryOutcome.SUCCEEDED
        elif status == "waiting":
            outcome = QueryOutcome.WAITING_INPUT
        else:
            outcome = QueryOutcome.FAILED

        response = str(legacy.get("response") or legacy.get("answer") or "")
        error_text = str(legacy.get("error") or "")
        blocks = tuple(
            dict(item)
            for item in (legacy.get("response_blocks") or [])
            if isinstance(item, Mapping)
        )
        artifacts: list[Mapping[str, Any]] = []
        for kind, field in (("chart", "chart_items"), ("table", "table_items")):
            for item in legacy.get(field) or []:
                if isinstance(item, Mapping):
                    artifacts.append({"kind": kind, **dict(item)})

        return QueryResult(
            run_id=run.run_id,
            session_id=run._session_id,
            outcome=outcome,
            response=response,
            intent=str(legacy["intent"]) if legacy.get("intent") is not None else None,
            response_blocks=blocks,
            artifacts=tuple(artifacts),
            evidence_id=str(legacy["pack_id"]) if legacy.get("pack_id") else None,
            error=MappingProxyType({"message": error_text}) if error_text else None,
            legacy_payload=MappingProxyType(legacy),
        )
