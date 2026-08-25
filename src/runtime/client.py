"""Adapter-facing helpers for consuming QueryRuntime results consistently."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from .query_runtime import (
    CancelQuery,
    QueryEvent,
    QueryOutcome,
    QueryRequest,
    QueryResult,
    QueryRuntime,
)


EventHandler = Callable[[QueryEvent], bool | Awaitable[bool]]


class QueryRuntimeClient:
    """Consume one Runtime run without owning its lifecycle or event loop."""

    def __init__(self, runtime: QueryRuntime) -> None:
        self._runtime = runtime

    async def collect(
        self,
        request: QueryRequest,
        *,
        event_handler: EventHandler | None = None,
    ) -> QueryResult:
        run = await self._runtime.start(request)
        cancel_sent = False
        async for event in run.events():
            if event_handler is None or cancel_sent:
                continue
            decision = event_handler(event)
            if inspect.isawaitable(decision):
                decision = await decision
            if decision:
                cancel_sent = await self._runtime.cancel(
                    CancelQuery(
                        principal=request.principal,
                        session_id=request.session_id,
                        run_id=run.run_id,
                    )
                )
        return await run.result()


def project_legacy_result(result: QueryResult) -> dict[str, Any]:
    """Project the authoritative Runtime outcome onto the legacy result shape."""
    payload = dict(result.legacy_payload)
    if result.outcome is QueryOutcome.CANCELLED:
        payload.update(status="error", error="查询已取消")
    elif result.outcome is QueryOutcome.TIMED_OUT:
        payload.update(status="error", error="查询执行超时")
    elif result.outcome is QueryOutcome.FAILED:
        message = (
            str(result.error.get("message") or "")
            if result.error is not None
            else ""
        )
        payload.update(status="error", error=message or "查询执行失败")
    elif result.outcome is QueryOutcome.WAITING_INPUT:
        payload["status"] = "waiting"
    else:
        payload["status"] = "success"
    return payload
