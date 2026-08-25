from __future__ import annotations

import httpx
import pytest
from pathlib import Path

from scripts.testing.scenario import (
    ScenarioExecutionError,
    ScenarioRunner,
    parse_sse,
    scenario_from_mapping,
)


def test_scenario_captures_variables_and_always_runs_cleanup() -> None:
    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": "token-1", "token_type": "bearer"})
        if request.method == "POST" and request.url.path == "/api/sessions":
            assert request.headers["authorization"] == "Bearer token-1"
            return httpx.Response(200, json={"session_id": "session-1", "name": "test"})
        if request.method == "DELETE" and request.url.path == "/api/sessions/session-1":
            return httpx.Response(200, json={"success": True})
        raise AssertionError(f"unexpected request: {request.method} {request.url.path}")

    scenario = scenario_from_mapping(
        {
            "name": "session lifecycle",
            "required_variables": ["email", "password"],
            "steps": [
                {
                    "name": "login",
                    "request": {
                        "method": "POST",
                        "path": "/api/auth/login",
                        "json": {"email": "${email}", "password": "${password}"},
                    },
                    "expect": {"status": 200, "json_paths": {"access_token": {"$type": "string"}}},
                    "capture": {"access_token": "json.access_token"},
                },
                {
                    "name": "create session",
                    "request": {
                        "method": "POST",
                        "path": "/api/sessions",
                        "headers": {"Authorization": "Bearer ${access_token}"},
                        "json": {"name": "test"},
                    },
                    "capture": {"session_id": "json.session_id"},
                },
            ],
            "cleanup": [
                {
                    "name": "delete session",
                    "if_variables": ["access_token", "session_id"],
                    "request": {
                        "method": "DELETE",
                        "path": "/api/sessions/${session_id}",
                        "headers": {"Authorization": "Bearer ${access_token}"},
                    },
                }
            ],
        }
    )

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://localhost") as client:
        result = ScenarioRunner(client).run(
            scenario,
            variables={"email": "test@example.com", "password": "not-logged"},
        )

    assert requests == [
        ("POST", "/api/auth/login"),
        ("POST", "/api/sessions"),
        ("DELETE", "/api/sessions/session-1"),
    ]
    assert result.variables["access_token"] == "token-1"
    assert result.variables["session_id"] == "session-1"
    assert result.steps[-1].cleanup is True


def test_scenario_asserts_sse_event_order_and_payload() -> None:
    body = (
        'event: status\ndata: {"message":"working"}\n\n'
        'event: token\ndata: {"text":"hello"}\n\n'
        'event: done\ndata: {"pack_id":"pack-1"}\n\n'
    )
    scenario = scenario_from_mapping(
        {
            "name": "stream",
            "steps": [
                {
                    "name": "chat",
                    "request": {"method": "POST", "path": "/api/chat/stream"},
                    "expect": {
                        "status": 200,
                        "sse_events": [
                            "status",
                            {"event": "token", "data_contains": {"text": "hello"}},
                            {"event": "done", "data_paths": {"pack_id": {"$matches": "^pack-"}}},
                        ],
                    },
                    "capture": {"pack_id": "sse.done.pack_id"},
                }
            ],
        }
    )

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    with httpx.Client(transport=transport, base_url="http://localhost") as client:
        result = ScenarioRunner(client).run(scenario)

    assert result.variables["pack_id"] == "pack-1"
    assert [event.event for event in parse_sse(body)] == ["status", "token", "done"]


def test_scenario_failure_still_runs_available_cleanup() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path == "/cleanup":
            return httpx.Response(200, json={"success": True})
        return httpx.Response(500, json={"detail": "broken"})

    scenario = scenario_from_mapping(
        {
            "name": "cleanup on failure",
            "variables": {"resource_id": "resource-1"},
            "steps": [
                {
                    "name": "fails",
                    "request": {"method": "GET", "path": "/fails"},
                    "expect": {"status": 200},
                }
            ],
            "cleanup": [
                {
                    "name": "cleanup",
                    "if_variables": ["resource_id"],
                    "request": {"method": "DELETE", "path": "/cleanup"},
                }
            ],
        }
    )

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://localhost") as client:
        with pytest.raises(ScenarioExecutionError, match="expected status"):
            ScenarioRunner(client).run(scenario)

    assert requests == ["/fails", "/cleanup"]


def test_scenario_supports_multipart_file_upload(tmp_path: Path) -> None:
    upload = tmp_path / "sample.csv"
    upload.write_text("name,value\nA,1\n", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["content-type"].startswith("multipart/form-data;")
        assert b"sample.csv" in request.content
        assert b"name,value" in request.content
        return httpx.Response(200, json={"uploaded": True})

    scenario = scenario_from_mapping(
        {
            "name": "upload",
            "required_variables": ["csv_path"],
            "steps": [
                {
                    "name": "upload file",
                    "request": {
                        "method": "POST",
                        "path": "/api/files/upload",
                        "files": {
                            "file": {
                                "path": "${csv_path}",
                                "content_type": "text/csv",
                            }
                        },
                    },
                    "expect": {"status": 200, "json_contains": {"uploaded": True}},
                }
            ],
        }
    )

    with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://localhost") as client:
        result = ScenarioRunner(client).run(scenario, variables={"csv_path": str(upload)})

    assert result.steps[0].status_code == 200
