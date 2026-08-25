from __future__ import annotations

import asyncio
import threading

import pytest

from src.runtime import (
    DatabaseSessionAuthorizer,
    LegacyQueryExecutor,
    Principal,
    QueryRequest,
    QueryRuntime,
    get_or_create_query_runtime,
)
from src.router import IntentResult
from src.services.context_manager import ContextManager


@pytest.mark.asyncio
async def test_application_core_creates_isolated_overlapping_query_scopes(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root_core = api_harness.core
    owner = root_core.context_manager.db.get_user_by_email(api_harness.admin_email)
    first_session = root_core.create_session("Scope A", user_id=owner["id"])
    second_session = root_core.create_session("Scope B", user_id=owner["id"])
    barrier = threading.Barrier(2)
    lock = threading.Lock()
    scope_ids: set[int] = set()
    manager_ids: set[int] = set()
    artifact_namespaces: set[str] = set()
    active = 0
    max_active = 0

    def isolated_query(self, query, **kwargs):
        nonlocal active, max_active
        self._last_intent_result = query
        with lock:
            scope_ids.add(id(self))
            manager_ids.add(id(self.context_manager))
            artifact_namespaces.add(self.artifact_namer.namespace)
            active += 1
            max_active = max(max_active, active)
        try:
            barrier.wait(timeout=2)
            assert self._last_intent_result == query
            return {"status": "success", "response": query}
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(type(root_core), "_process_query_legacy", isolated_query)
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(root_core.context_manager.db),
        executor=LegacyQueryExecutor(scope_factory=root_core.create_query_scope),
    )

    first = await runtime.start(
        QueryRequest(
            session_id=first_session,
            query="first",
            principal=Principal(subject=owner["id"]),
        )
    )
    second = await runtime.start(
        QueryRequest(
            session_id=second_session,
            query="second",
            principal=Principal(subject=owner["id"]),
        )
    )
    first_result, second_result = await asyncio.gather(first.result(), second.result())

    assert first_result.response == "first"
    assert second_result.response == "second"
    assert max_active == 2
    assert len(scope_ids) == 2
    assert id(root_core) not in scope_ids
    assert len(manager_ids) == 2
    assert id(root_core.context_manager) not in manager_ids
    assert artifact_namespaces == {first.run_id, second.run_id}


@pytest.mark.asyncio
async def test_query_scope_routes_with_the_requested_session_context(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src import main_workflow

    root_core = api_harness.core
    owner = root_core.context_manager.db.get_user_by_email(api_harness.admin_email)
    session_id = root_core.create_session("Explicit route context", user_id=owner["id"])
    routed_sessions = []

    def build_enhanced_query(self, query, session_id=None):
        routed_sessions.append(session_id)
        return query

    monkeypatch.setattr(ContextManager, "build_enhanced_query", build_enhanced_query)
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
            "response": "ok",
        },
    )
    runtime = QueryRuntime(
        authorize=DatabaseSessionAuthorizer(root_core.context_manager.db),
        executor=LegacyQueryExecutor(scope_factory=root_core.create_query_scope),
    )

    run = await runtime.start(
        QueryRequest(
            session_id=session_id,
            query="hello",
            principal=Principal(subject=owner["id"]),
        )
    )
    result = await run.result()

    assert result.response == "ok"
    assert routed_sessions == [session_id]


def test_query_scope_reuses_initialized_database_without_running_schema_setup(
    api_harness,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root_core = api_harness.core
    database = root_core.context_manager.db

    def fail_schema_setup(self) -> None:
        raise AssertionError("query scope must not initialize the database schema")

    monkeypatch.setattr(type(database), "_ensure_db_exists", fail_schema_setup)

    scope = root_core.create_query_scope()

    assert scope.context_manager is not root_core.context_manager
    assert scope.context_manager.db is database


def test_application_core_has_one_process_runtime_factory(api_harness) -> None:
    first = get_or_create_query_runtime(api_harness.core, timeout_seconds=30)
    second = get_or_create_query_runtime(api_harness.core, timeout_seconds=30)

    assert first is second
