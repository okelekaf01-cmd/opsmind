from __future__ import annotations

import threading

import pytest

from src.runtime import (
    Principal,
    QueryOutcome,
    QueryRequest,
    QueryResult,
    QueryRuntime,
    QueryRuntimeClient,
    SessionSnapshot,
    project_legacy_result,
)


class CancelAfterToolExecutor:
    def __init__(self) -> None:
        self.cancel_seen = threading.Event()

    def execute(self, request, context, emit):
        emit("tool", {"name": "db_execute_sql", "status": "done"})
        assert context.cancellation_token.wait(timeout=2)
        self.cancel_seen.set()
        return {"status": "success", "response": "late result"}


def _authorize(principal: Principal, session_id: str) -> SessionSnapshot:
    return SessionSnapshot(session_id=session_id, owner_id=principal.subject, data={})


def test_legacy_projection_uses_runtime_cancellation_as_authoritative() -> None:
    result = QueryResult(
        run_id="run-1",
        session_id="session-1",
        outcome=QueryOutcome.CANCELLED,
        response="late success",
        intent="DATA",
        response_blocks=(),
        artifacts=(),
        evidence_id=None,
        error=None,
        legacy_payload={"status": "success", "response": "late success"},
    )

    projected = project_legacy_result(result)

    assert projected["status"] == "error"
    assert projected["error"] == "查询已取消"
    assert projected["response"] == "late success"


@pytest.mark.asyncio
async def test_runtime_client_can_cancel_from_a_semantic_event() -> None:
    executor = CancelAfterToolExecutor()
    runtime = QueryRuntime(authorize=_authorize, executor=executor)
    request = QueryRequest(
        session_id="sql-only",
        query="generate sql",
        principal=Principal(subject="evaluator"),
    )

    result = await QueryRuntimeClient(runtime).collect(
        request,
        event_handler=lambda event: event.kind == "tool.completed",
    )

    assert executor.cancel_seen.is_set()
    assert result.outcome is QueryOutcome.CANCELLED
