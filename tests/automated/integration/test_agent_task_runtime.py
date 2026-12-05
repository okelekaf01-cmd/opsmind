from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.agent_tasks import (
    AttemptStatus,
    DagPlan,
    DagStepSpec,
    DeterministicVerifier,
    DurableScheduler,
    LeaseLostError,
    SQLiteTaskStore,
    StepExecutionResult,
    TaskNotFoundError,
    TaskService,
    TaskStatus,
    StepStatus,
)
from src.api.task_runtime import QueryRuntimeTaskVerifier
from src.services.evidence_pack import EvidencePack


@pytest.fixture
def store(tmp_path):
    with SQLiteTaskStore(tmp_path / "tasks.db") as task_store:
        yield task_store


@pytest.fixture
def clock(monkeypatch):
    current = [datetime(2026, 10, 13, tzinfo=timezone.utc)]
    monkeypatch.setattr("src.agent_tasks.store._now", lambda: current[0])

    def advance(seconds):
        current[0] += timedelta(seconds=seconds)

    return advance


def create(store, *, dag=None):
    return TaskService(store).create_dag_task(
        project_id="synthetic-project",
        principal_id="owner",
        objective="Compare synthetic totals",
        input_snapshot={"session_id": "session", "principal_id": "owner", "objective": "Compare"},
        dag=dag,
    )


def single_step():
    return DagPlan("dag/v1", (DagStepSpec("query", "sql_investigation", "sql_worker"),))


def verifying_run(store):
    snapshot = create(store, dag=single_step())
    step, attempt, lease = store.claim_ready_step(worker_id="worker")
    finished = store.complete_attempt(
        step_id=step.step_id, attempt_id=attempt.attempt_id,
        lease_token=lease.token, output={"response": "Synthetic result"},
    )
    outcome = DeterministicVerifier().verify(contract={}, steps=(finished,))
    return snapshot, outcome


def test_task_creation_readback_and_owner_isolation(store):
    snapshot = create(store, dag=single_step())
    assert TaskService(store).get(task_id=snapshot.task.task_id, principal_id="owner") == snapshot
    assert store.list_tasks(project_id="synthetic-project", principal_id="owner") == (snapshot.task,)
    for task_id, owner in [(snapshot.task.task_id, "other"), ("missing", "owner")]:
        with pytest.raises(TaskNotFoundError):
            TaskService(store).get(task_id=task_id, principal_id=owner)


def test_expired_planner_cannot_install_or_append_events(store, clock):
    snapshot = create(store)
    run, token = store.claim_planning_task(worker_id="old", lease_seconds=10)
    before = store.task_events(snapshot.task.task_id, "owner")
    clock(10)
    with pytest.raises(LeaseLostError):
        store.heartbeat_planning_claim(run_id=run.run_id, token=token)
    with pytest.raises(LeaseLostError):
        store.install_dag(run_id=run.run_id, plan=single_step(), planner_token=token)
    assert store.task_events(snapshot.task.task_id, "owner") == before
    assert store.get_run(run.run_id, "owner").status == TaskStatus.PLANNING


def test_reclaimed_planner_rejects_old_token_and_accepts_current_token(store, clock):
    create(store)
    run, old_token = store.claim_planning_task(worker_id="old", lease_seconds=10)
    clock(11)
    _, new_token = store.claim_planning_task(worker_id="new", lease_seconds=10)
    with pytest.raises(LeaseLostError):
        store.install_dag(run_id=run.run_id, plan=single_step(), planner_token=old_token)
    assert store.install_dag(run_id=run.run_id, plan=single_step(), planner_token=new_token).status == TaskStatus.READY


def test_expired_verifier_cannot_publish_success_or_append_events(store, clock):
    snapshot, outcome = verifying_run(store)
    run, token = store.claim_verifying_run(worker_id="old", lease_seconds=10)
    before = store.task_events(snapshot.task.task_id, "owner")
    clock(10)
    with pytest.raises(LeaseLostError):
        store.heartbeat_verifier_claim(run_id=run.run_id, token=token)
    with pytest.raises(LeaseLostError):
        store.record_verifier_decision(run_id=run.run_id, outcome=outcome, verification_token=token)
    assert store.task_events(snapshot.task.task_id, "owner") == before
    assert store.get_task(snapshot.task.task_id, "owner").status == TaskStatus.VERIFYING


def test_reclaimed_verifier_rejects_old_token_and_accepts_current_token(store, clock):
    snapshot, outcome = verifying_run(store)
    run, old_token = store.claim_verifying_run(worker_id="old", lease_seconds=10)
    clock(11)
    _, token = store.claim_verifying_run(worker_id="new", lease_seconds=10)
    with pytest.raises(LeaseLostError):
        store.record_verifier_decision(run_id=run.run_id, outcome=outcome, verification_token=old_token)
    store.record_verifier_decision(run_id=run.run_id, outcome=outcome, verification_token=token)
    assert store.get_task(snapshot.task.task_id, "owner").status == TaskStatus.SUCCEEDED


def test_expired_step_rejects_late_result_after_reclaim(store, clock):
    create(store, dag=single_step())
    step, attempt, lease = store.claim_ready_step(worker_id="old", lease_seconds=10)
    clock(11)
    with pytest.raises(LeaseLostError):
        store.heartbeat(step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token)
    assert store.recover_expired_leases() == 1
    new_step, new_attempt, new_lease = store.claim_ready_step(worker_id="new", lease_seconds=10)
    with pytest.raises(LeaseLostError):
        store.complete_attempt(step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, output={"response": "old"})
    finished = store.complete_attempt(step_id=new_step.step_id, attempt_id=new_attempt.attempt_id, lease_token=new_lease.token, output={"response": "new"})
    assert finished.output == {"response": "new"}


def test_ready_nodes_only_wait_for_their_own_dependencies(store):
    create(store, dag=DagPlan("dag/v1", (
        DagStepSpec("a", "query", "sql_worker"),
        DagStepSpec("b", "query", "sql_worker"),
        DagStepSpec("c", "query", "sql_worker", dependencies=("a",)),
        DagStepSpec("d", "report", "report_worker", dependencies=("a", "b", "c")),
    )))
    a, attempt_a, lease_a = store.claim_ready_step(worker_id="a")
    b, attempt_b, lease_b = store.claim_ready_step(worker_id="b")
    assert {a.logical_key, b.logical_key} == {"a", "b"}
    assert store.claim_ready_step(worker_id="blocked") is None
    store.complete_attempt(step_id=a.step_id, attempt_id=attempt_a.attempt_id, lease_token=lease_a.token, output={"response": "a"})
    c, attempt_c, lease_c = store.claim_ready_step(worker_id="c")
    assert c.logical_key == "c"
    assert c.input["dependency_outputs"]["a"]["response"] == "a"
    store.complete_attempt(step_id=c.step_id, attempt_id=attempt_c.attempt_id, lease_token=lease_c.token, output={"response": "c"})
    assert store.claim_ready_step(worker_id="blocked") is None
    store.complete_attempt(step_id=b.step_id, attempt_id=attempt_b.attempt_id, lease_token=lease_b.token, output={"response": "b"})
    d, _, _ = store.claim_ready_step(worker_id="d")
    assert d.logical_key == "d"
    assert set(d.input["dependency_outputs"]) == {"a", "b", "c"}


def test_failed_prerequisite_cannot_release_its_dependent_step(store):
    snapshot = create(store, dag=DagPlan("dag/v1", (
        DagStepSpec("query", "query", "sql_worker"),
        DagStepSpec("report", "report", "report_worker", dependencies=("query",)),
    )))
    step, attempt, lease = store.claim_ready_step(worker_id="worker")
    store.fail_attempt(step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, status=AttemptStatus.FAILED_FINAL, error={"reason": "synthetic_failure"})
    assert store.claim_ready_step(worker_id="report") is None
    assert store.get_task(snapshot.task.task_id, "owner").status == TaskStatus.FAILED


def test_cancelled_task_does_not_accept_an_inflight_success(store):
    snapshot = create(store, dag=single_step())
    step, attempt, lease = store.claim_ready_step(worker_id="worker")
    store.request_cancel(snapshot.task.task_id, "owner")
    with pytest.raises(LeaseLostError):
        store.complete_attempt(step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, output={"response": "late"})
    assert store.get_task(snapshot.task.task_id, "owner").status == TaskStatus.CANCELLED


def test_readonly_retry_is_bounded_by_the_saved_limit(store):
    create(store, dag=DagPlan("dag/v1", (DagStepSpec("query", "query", "sql_worker", retry_limit=1),)))
    first, attempt, lease = store.claim_ready_step(worker_id="worker")
    retry = store.fail_attempt(step_id=first.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, status=AttemptStatus.FAILED_RETRYABLE, error={"reason": "temporary"})
    assert retry.status == StepStatus.READY
    second, attempt, lease = store.claim_ready_step(worker_id="worker")
    final = store.fail_attempt(step_id=second.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, status=AttemptStatus.FAILED_RETRYABLE, error={"reason": "temporary"})
    assert final.status == StepStatus.FAILED
    assert store.claim_ready_step(worker_id="worker") is None


def test_task_journal_reopens_with_its_dag_and_events(tmp_path):
    path = tmp_path / "restart.db"
    with SQLiteTaskStore(path) as first:
        before = create(first, dag=single_step())
        events = first.task_events(before.task.task_id, "owner")
    with SQLiteTaskStore(path) as reopened:
        assert reopened.task_snapshot(before.task.task_id, "owner") == before
        assert reopened.task_events(before.task.task_id, "owner") == events
        assert reopened.claim_ready_step(worker_id="after-restart")[0].logical_key == "query"


def test_competing_sqlite_workers_cannot_claim_the_same_ready_step(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    path = tmp_path / "competing.db"
    with SQLiteTaskStore(path) as first, SQLiteTaskStore(path) as second:
        create(first, dag=single_step())
        barrier = Barrier(2)

        def claim(store, worker):
            barrier.wait(timeout=5)
            return store.claim_ready_step(worker_id=worker)

        with ThreadPoolExecutor(max_workers=2) as workers:
            attempts = [workers.submit(claim, first, "a"), workers.submit(claim, second, "b")]
            results = [attempt.result(timeout=5) for attempt in attempts]
        assert sum(result is not None for result in results) == 1


@pytest.mark.asyncio
async def test_scheduler_runs_dag_then_verifier_and_preserves_event_order(store):
    snapshot = create(store, dag=single_step())

    async def execute(step):
        return StepExecutionResult(AttemptStatus.SUCCEEDED, output={"response": "Synthetic result"})

    scheduler = DurableScheduler(store, execute)
    for _ in range(3):
        await scheduler.tick()
        await scheduler.drain()
    final = store.task_snapshot(snapshot.task.task_id, "owner")
    assert final.task.status == TaskStatus.SUCCEEDED
    assert final.verifier_results[-1].decision.value == "PASS"
    events = store.task_events(snapshot.task.task_id, "owner")
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))


def test_cycle_is_rejected_before_a_task_is_persisted(store):
    with pytest.raises(ValueError, match="acyclic"):
        create(store, dag=DagPlan("dag/v1", (
            DagStepSpec("a", "query", "sql_worker", dependencies=("b",)),
            DagStepSpec("b", "query", "sql_worker", dependencies=("a",)),
        )))
    assert store.list_tasks(project_id=None, principal_id="owner") == ()


@pytest.mark.parametrize("fault", ["none", "missing", "unverified", "other_owner", "other_session", "extra_fake_ref", "unsupported_check", "missing_output"])
def test_production_task_verifier_resolves_evidence_instead_of_trusting_refs(store, temp_chat_db, fault):
    from dataclasses import replace

    owner = temp_chat_db.create_user(email="owner@example.test", password_hash="synthetic", display_name="Owner")["id"]
    other = temp_chat_db.create_user(email="other@example.test", password_hash="synthetic", display_name="Other")["id"]
    session = temp_chat_db.create_session(user_id=owner)
    pack_session = temp_chat_db.create_session(user_id=owner) if fault == "other_session" else session
    pack_owner = other if fault == "other_owner" else owner
    if fault == "other_owner":
        pack_session = temp_chat_db.create_session(user_id=other)
    pack_id = EvidencePack.create(
        session_id=pack_session, message_id="synthetic-message", user_id=pack_owner,
        verified=fault != "unverified", execution_mode="harness", tool_calls_log=[],
        artifacts={}, model_version="synthetic", database=temp_chat_db,
    )
    create(store, dag=single_step())
    step, attempt, lease = store.claim_ready_step(worker_id="worker")
    evidence_id = "nonexistent" if fault == "missing" else pack_id
    refs = [evidence_id, "nonexistent-extra"] if fault == "extra_fake_ref" else [evidence_id]
    finished = store.complete_attempt(
        step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token,
        output={"response": "Synthetic result", "evidence_id": evidence_id, "evidence_refs": refs},
    )
    finished = replace(finished, input={**finished.input, "principal_id": owner, "session_id": session})
    if fault == "unsupported_check":
        finished = replace(finished, acceptance_checks={"claim_must_be_true": True})
    elif fault == "missing_output":
        finished = replace(finished, acceptance_checks={"required_output_keys": ["missing"]})
    result = QueryRuntimeTaskVerifier(temp_chat_db).verify(contract={}, steps=(finished,))
    expected = "PASS" if fault == "none" else "WAITING_INPUT" if fault == "unsupported_check" else "NEED_MORE_EVIDENCE"
    assert result.decision.value == expected


def test_production_task_verifier_rejects_no_evidence_even_with_nonempty_output(store, temp_chat_db):
    snapshot, _ = verifying_run(store)
    result = QueryRuntimeTaskVerifier(temp_chat_db).verify(
        contract={}, steps=store.task_snapshot(snapshot.task.task_id, "owner").steps,
    )
    assert result.decision.value == "NEED_MORE_EVIDENCE"


def test_report_cannot_add_unresolved_evidence_to_a_verified_investigation(store, temp_chat_db):
    from dataclasses import replace

    owner = temp_chat_db.create_user(email="report@example.test", password_hash="synthetic", display_name="Owner")["id"]
    session = temp_chat_db.create_session(user_id=owner)
    pack = EvidencePack.create(session_id=session, message_id="synthetic", user_id=owner, verified=True, execution_mode="harness", tool_calls_log=[], artifacts={}, model_version="synthetic", database=temp_chat_db)
    snapshot, _ = verifying_run(store)
    step = store.task_snapshot(snapshot.task.task_id, "owner").steps[0]
    step = replace(step, input={"principal_id": owner, "session_id": session}, output={"evidence_id": pack, "evidence_refs": [pack], "response": "Synthetic"})
    report = replace(step, worker_role="report_worker", logical_key="report", output={"response": "Synthetic", "evidence_refs": ["fabricated"]})
    assert QueryRuntimeTaskVerifier(temp_chat_db).verify(contract={}, steps=(step, report)).decision.value == "NEED_MORE_EVIDENCE"


@pytest.mark.asyncio
@pytest.mark.parametrize("plan_source", (None, "steps", "plan"))
async def test_http_task_to_query_worker_report_and_verified_completion(store, temp_chat_db, plan_source):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.agent_tasks import WorkerRegistry
    from src.api.dependencies import get_current_user
    from src.api.deps import get_opsmind_core
    from src.api.routers.tasks import get_task_service, router
    from src.api.task_runtime import DeterministicReportWorker, QueryRuntimeTaskExecutor
    from src.runtime import QueryOutcome, QueryResult

    owner = temp_chat_db.create_user(email="flow@example.test", password_hash="synthetic", display_name="Owner")
    session = temp_chat_db.create_session(user_id=owner["id"])
    pack_id = EvidencePack.create(
        session_id=session, message_id="synthetic", user_id=owner["id"], verified=True,
        execution_mode="harness", tool_calls_log=[], artifacts={}, model_version="synthetic",
        database=temp_chat_db,
    )

    class LocalQueryRun:
        async def events(self):
            from src.runtime import QueryEvent
            yield QueryEvent("query", session, 1, "started", {}, datetime.now(timezone.utc))

        async def result(self):
            return QueryResult("query", session, QueryOutcome.SUCCEEDED, "Synthetic total 10", "DATA", (), (), pack_id, None, {})

    class LocalRuntime:
        async def start(self, request):
            assert request.principal.subject == owner["id"]
            assert request.session_id == session
            assert request.mode == "investigate"
            return LocalQueryRun()

    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[get_opsmind_core] = lambda: SimpleNamespace(context_manager=SimpleNamespace(db=temp_chat_db))
    app.dependency_overrides[get_task_service] = lambda: TaskService(store)
    scheduler = DurableScheduler(
        store,
        worker_registry=WorkerRegistry({"sql_worker": QueryRuntimeTaskExecutor(LocalRuntime(), store), "report_worker": DeterministicReportWorker()}),
        verifier=QueryRuntimeTaskVerifier(temp_chat_db),
    )
    with TestClient(app) as client:
        request_body = {"session_id": session, "objective": "Compare synthetic totals"}
        if plan_source:
            steps = [
                {"key": "investigate", "kind": "sql_investigation", "input": {"principal_id": "foreign-owner", "session_id": "foreign-session"}},
                {"key": "report", "kind": "report", "dependencies": ["investigate"]},
            ]
            request_body[plan_source] = steps if plan_source == "steps" else {"steps": steps}
        created = client.post("/api/tasks", json=request_body)
        assert created.status_code == 201, created.text
        task_id = created.json()["task"]["task_id"]
        if plan_source:
            for step in created.json()["steps"]:
                assert step["input"]["principal_id"] == owner["id"]
                assert step["input"]["session_id"] == session
        for _ in range(5):
            await scheduler.tick()
            await scheduler.drain()
        detail = client.get(f"/api/tasks/{task_id}")
        assert detail.status_code == 200
        payload = detail.json()
        assert payload["task"]["status"] == "SUCCEEDED"
        assert [step["logical_key"] for step in payload["steps"]] == ["investigate", "report"]
        assert payload["steps"][1]["output"]["response"] == "Synthetic total 10"
        assert payload["verifier_results"][-1]["decision"] == "PASS"
        app.dependency_overrides[get_current_user] = lambda: {"id": "other-owner"}
        assert client.get(f"/api/tasks/{task_id}").status_code == 404
