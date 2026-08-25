from __future__ import annotations

import asyncio
import threading

import pytest

from src.router import IntentResult
from src.runtime import (
    DatabaseSessionAuthorizer,
    CancelQuery,
    LegacyQueryExecutor,
    Principal,
    QueryRequest,
    QueryRuntime,
    QueryRuntimeClient,
    QueryOutcome,
)
from src.services.evidence_pack import EvidencePack


@pytest.mark.asyncio
async def test_success_persists_one_assistant_then_binds_evidence_to_its_real_id(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src import main_workflow

    root_core = api_harness.core
    owner = root_core.context_manager.db.get_user_by_email(api_harness.admin_email)
    session_id = root_core.create_session("Runtime persistence", user_id=owner["id"])
    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", confidence=1.0),
    )
    monkeypatch.setattr(
        type(root_core),
        "_handle_chat_query",
        lambda self, **kwargs: {
            "status": "success",
            "intent": "CHAT",
            "response": "persisted answer",
            "_evidence_draft": {
                "verified": True,
                "execution_mode": "chat",
                "tool_calls_log": [],
                "model_version": "fake-model",
            },
        },
    )
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(root_core.context_manager.db),
        executor=LegacyQueryExecutor(scope_factory=root_core.create_query_scope),
    )

    result = await QueryRuntimeClient(runtime).collect(
        QueryRequest(
            session_id=session_id,
            query="persist this",
            principal=Principal(subject=owner["id"]),
        )
    )
    messages = root_core.context_manager.db.get_messages(session_id)
    assistant_messages = [message for message in messages if message["role"] == "assistant"]
    evidence = EvidencePack.get_by_id(
        result.legacy_payload["pack_id"],
        user_id=owner["id"],
        database=root_core.context_manager.db,
    )

    assert len([message for message in messages if message["role"] == "user"]) == 1
    assert len(assistant_messages) == 1
    assert evidence is not None
    assert evidence["message_id"] == str(assistant_messages[0]["id"])


@pytest.mark.asyncio
async def test_cancelled_late_success_cannot_persist_assistant_or_evidence(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src import main_workflow

    root_core = api_harness.core
    owner = root_core.context_manager.db.get_user_by_email(api_harness.admin_email)
    session_id = root_core.create_session("Cancelled persistence", user_id=owner["id"])
    started = threading.Event()
    release = threading.Event()
    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", confidence=1.0),
    )

    def late_success(self, **kwargs):
        started.set()
        assert release.wait(timeout=2)
        return {
            "status": "success",
            "intent": "CHAT",
            "response": "must not persist",
            "_evidence_draft": {
                "verified": True,
                "execution_mode": "chat",
                "tool_calls_log": [],
                "model_version": "fake-model",
            },
        }

    monkeypatch.setattr(type(root_core), "_handle_chat_query", late_success)
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(root_core.context_manager.db),
        executor=LegacyQueryExecutor(scope_factory=root_core.create_query_scope),
    )
    request = QueryRequest(
        session_id=session_id,
        query="cancel this",
        principal=Principal(subject=owner["id"]),
    )
    run = await runtime.start(request)
    assert await asyncio.to_thread(started.wait, 1)

    assert await runtime.cancel(
        CancelQuery(
            principal=request.principal,
            session_id=session_id,
            run_id=run.run_id,
        )
    )
    release.set()
    result = await run.result()
    messages = root_core.context_manager.db.get_messages(session_id)
    evidence = EvidencePack.get_by_session(
        session_id,
        user_id=owner["id"],
        database=root_core.context_manager.db,
    )

    assert result.outcome is QueryOutcome.CANCELLED
    assert [message["role"] for message in messages] == ["user"]
    assert evidence == []


@pytest.mark.asyncio
async def test_evidence_failure_keeps_answer_but_marks_it_unverified(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src import main_workflow

    root_core = api_harness.core
    owner = root_core.context_manager.db.get_user_by_email(api_harness.admin_email)
    session_id = root_core.create_session("Evidence failure", user_id=owner["id"])
    monkeypatch.setattr(
        main_workflow,
        "classify_query",
        lambda query: IntentResult(primary="CHAT", confidence=1.0),
    )
    monkeypatch.setattr(
        type(root_core),
        "_handle_chat_query",
        lambda self, **kwargs: {
            "status": "success",
            "intent": "CHAT",
            "response": "answer survives",
            "verified": True,
            "_evidence_draft": {
                "verified": True,
                "execution_mode": "chat",
                "tool_calls_log": [],
                "model_version": "fake-model",
            },
        },
    )
    monkeypatch.setattr(
        EvidencePack,
        "create",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("evidence unavailable")),
    )
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(root_core.context_manager.db),
        executor=LegacyQueryExecutor(scope_factory=root_core.create_query_scope),
    )

    result = await QueryRuntimeClient(runtime).collect(
        QueryRequest(
            session_id=session_id,
            query="keep answer",
            principal=Principal(subject=owner["id"]),
        )
    )
    payload = result.legacy_payload
    messages = root_core.context_manager.db.get_messages(session_id)

    assert payload["status"] == "success"
    assert payload["verified"] is False
    assert payload["evidence_error"] == "evidence unavailable"
    assert "pack_id" not in payload
    assert [message["role"] for message in messages] == ["user", "assistant"]
