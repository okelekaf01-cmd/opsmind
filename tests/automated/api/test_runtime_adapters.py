from __future__ import annotations

import json

import pytest

from src.runtime import DatabaseSessionAuthorizer, QueryRuntime


class McpExecutor:
    def execute(self, request, context, emit):
        return {
            "status": "success",
            "response": f"runtime: {request.query}",
            "chart_files": ["chart.html"],
            "tables": [{"name": "summary"}],
        }


class FeishuExecutor:
    def execute(self, request, context, emit):
        return {
            "status": "success",
            "intent": "CHAT",
            "response": f"runtime: {request.query}",
        }


class RecordingPusher:
    def __init__(self) -> None:
        self.texts = []

    def push_text(self, chat_id, text):
        self.texts.append((chat_id, text))
        return {"success": True}


def test_mcp_analyze_data_uses_shared_runtime_instead_of_core_process_query(
    api_harness,
    monkeypatch,
) -> None:
    from src.api.deps import get_query_runtime
    from src.api.main import app
    from src import main_workflow

    session_id = api_harness.core.create_session(
        "MCP Runtime",
        user_id="mcp_client",
    )
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(api_harness.core.context_manager.db),
        executor=McpExecutor(),
    )
    app.dependency_overrides[get_query_runtime] = lambda: runtime
    monkeypatch.setattr(main_workflow, "get_core", lambda: api_harness.core)
    monkeypatch.setattr(
        api_harness.core,
        "process_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("MCP must not call Core.process_query")
        ),
    )

    response = api_harness.client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "analyze_data",
                "arguments": {
                    "query": "revenue",
                    "session_id": session_id,
                },
            },
        },
    )
    payload = response.json()
    tool_result = json.loads(payload["result"]["content"][0]["text"])

    assert response.status_code == 200
    assert tool_result == {
        "success": True,
        "session_id": session_id,
        "answer": "runtime: revenue",
        "chart_files": ["chart.html"],
        "tables": [{"name": "summary"}],
    }


@pytest.mark.asyncio
async def test_feishu_background_adapter_uses_runtime_on_the_current_loop(
    api_harness,
    monkeypatch,
) -> None:
    from src.api.routers import feishu_bot
    from src.services import feishu_pusher

    owner = api_harness.core.context_manager.db.get_user_by_email(
        api_harness.admin_email
    )
    session_id = api_harness.core.create_session(
        "Feishu Runtime",
        user_id=owner["id"],
    )
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(api_harness.core.context_manager.db),
        executor=FeishuExecutor(),
    )
    pusher = RecordingPusher()
    monkeypatch.setattr(feishu_pusher, "FeishuPusher", lambda: pusher)
    monkeypatch.setattr(
        feishu_bot,
        "_resolve_session_for_chat",
        lambda *args, **kwargs: (session_id, owner["id"]),
    )
    monkeypatch.setattr(feishu_bot, "_handle_command", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        api_harness.core,
        "process_query",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Feishu must not call Core.process_query")
        ),
    )

    await feishu_bot._process_and_reply(
        core=api_harness.core,
        runtime=runtime,
        chat_id="chat-1",
        sender_open_id="sender-1",
        union_id="union-1",
        text="revenue",
    )

    assert pusher.texts == [("chat-1", "runtime: revenue")]
