from __future__ import annotations

import json
import threading

from src.runtime import DatabaseSessionAuthorizer, QueryRuntime


class SseExecutor:
    def __init__(self) -> None:
        self.requests = []

    def execute(self, request, context, emit):
        self.requests.append(request)
        emit("status", {"message": "runtime working"})
        emit("intent", {"primary": "DATA", "logic": "TREND", "domain": "SALES"})
        emit("tool", {"name": "db_execute_sql", "status": "running"})
        emit("tool", {"name": "db_execute_sql", "status": "done"})
        emit("token", {"content": "Revenue is 42"})
        return {
            "status": "success",
            "intent": "DATA",
            "response": "Revenue is 42",
            "response_streamed": True,
            "chart_items": [{"filename": "chart.html", "url": "/chart.html"}],
            "response_blocks": [{"type": "paragraph", "text": "Revenue is 42"}],
            "verified": True,
            "pack_id": "pack-runtime",
            "execution_mode": "db_query",
            "tool_calls_log": [{"name": "db_execute_sql", "status": "success"}],
        }


class StubbornSseExecutor:
    def __init__(self) -> None:
        self.started = threading.Event()
        self.cancel_seen = threading.Event()
        self.release = threading.Event()

    def execute(self, request, context, emit):
        emit("status", {"message": "runtime working"})
        self.started.set()
        assert context.cancellation_token.wait(timeout=2)
        self.cancel_seen.set()
        assert self.release.wait(timeout=2)
        return {
            "status": "success",
            "response": "late success",
            "response_streamed": True,
        }


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    parsed = []
    for frame in body.strip().split("\n\n"):
        lines = frame.splitlines()
        event = next(line[7:] for line in lines if line.startswith("event: "))
        data = next(line[6:] for line in lines if line.startswith("data: "))
        parsed.append((event, json.loads(data)))
    return parsed


def test_web_stream_projects_runtime_events_to_existing_sse_contract(api_harness) -> None:
    from src.api.deps import get_query_runtime
    from src.api.main import app

    login = api_harness.client.post(
        "/api/auth/login",
        json={
            "email": api_harness.admin_email,
            "password": api_harness.admin_password,
        },
    ).json()
    token = login["access_token"]
    session = api_harness.client.post(
        "/api/sessions",
        headers=_headers(token),
        json={"name": "Runtime SSE"},
    ).json()["session_id"]
    executor = SseExecutor()
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(api_harness.core.context_manager.db),
        executor=executor,
    )
    app.dependency_overrides[get_query_runtime] = lambda: runtime

    response = api_harness.client.post(
        "/api/chat/stream",
        headers=_headers(token),
        json={"session_id": session, "query": "show revenue"},
    )
    events = _parse_sse(response.text)

    assert response.status_code == 200
    assert [event for event, _ in events] == [
        "status",
        "intent",
        "tool",
        "tool",
        "token",
        "charts",
        "response_blocks",
        "done",
    ]
    assert events[0][1] == {"message": "runtime working"}
    assert events[1][1]["primary"] == "DATA"
    assert events[-1][1]["session_id"] == session
    assert events[-1][1]["pack_id"] == "pack-runtime"
    assert executor.requests[0].mode == "auto"


def test_web_stream_validates_and_propagates_requested_mode(api_harness) -> None:
    from src.api.deps import get_query_runtime
    from src.api.main import app

    login = api_harness.client.post(
        "/api/auth/login",
        json={"email": api_harness.admin_email, "password": api_harness.admin_password},
    ).json()
    token = login["access_token"]
    session = api_harness.client.post(
        "/api/sessions", headers=_headers(token), json={"name": "Mode propagation"}
    ).json()["session_id"]
    executor = SseExecutor()
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(api_harness.core.context_manager.db), executor=executor
    )
    app.dependency_overrides[get_query_runtime] = lambda: runtime

    investigate = api_harness.client.post(
        "/api/chat/stream",
        headers=_headers(token),
        json={"session_id": session, "query": "investigate revenue", "mode": "investigate"},
    )
    invalid = api_harness.client.post(
        "/api/chat/stream",
        headers=_headers(token),
        json={"session_id": session, "query": "investigate revenue", "mode": "unsupported"},
    )
    unauthenticated = api_harness.client.post(
        "/api/chat/stream",
        json={"session_id": session, "query": "investigate revenue", "mode": "investigate"},
    )

    assert investigate.status_code == 200
    assert executor.requests[0].mode == "investigate"
    assert invalid.status_code == 422
    assert unauthenticated.status_code == 401


def test_web_stop_keeps_session_busy_and_ignores_late_success(api_harness) -> None:
    from src.api.deps import get_query_runtime
    from src.api.main import app

    login = api_harness.client.post(
        "/api/auth/login",
        json={
            "email": api_harness.admin_email,
            "password": api_harness.admin_password,
        },
    ).json()
    token = login["access_token"]
    session = api_harness.client.post(
        "/api/sessions",
        headers=_headers(token),
        json={"name": "Runtime cancellation"},
    ).json()["session_id"]
    executor = StubbornSseExecutor()
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(api_harness.core.context_manager.db),
        executor=executor,
    )
    app.dependency_overrides[get_query_runtime] = lambda: runtime
    responses = {}

    def stream_request() -> None:
        responses["stream"] = api_harness.client.post(
            "/api/chat/stream",
            headers=_headers(token),
            json={"session_id": session, "query": "slow query"},
        )

    thread = threading.Thread(target=stream_request, daemon=True)
    thread.start()
    assert executor.started.wait(timeout=1)

    stop = api_harness.client.post(
        "/api/chat/stop",
        headers=_headers(token),
        json={"session_id": session},
    )
    assert stop.status_code == 200
    assert stop.json() == {"ok": True, "cancel_signaled": True}
    assert executor.cancel_seen.wait(timeout=1)

    conflict = api_harness.client.post(
        "/api/chat/stream",
        headers=_headers(token),
        json={"session_id": session, "query": "must wait"},
    )
    assert conflict.status_code == 409

    executor.release.set()
    thread.join(timeout=2)
    assert not thread.is_alive()
    events = _parse_sse(responses["stream"].text)
    assert events[-2] == ("error", {"message": "查询已取消"})
    assert events[-1] == ("done", {"session_id": session})
