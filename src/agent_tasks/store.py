"""Versioned SQLite persistence for Agent Mode tasks.

The database path is deliberately supplied by the composition root.  This store
does not share the application database or migrate application tables.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
import hashlib
from dataclasses import replace
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping

from .models import (
    Approval, ApprovalStatus, Attempt, AttemptStatus, Lease, Run, SideEffect,
    SideEffectClass, SideEffectStatus, Step, StepStatus, Task, TaskEvent,
    TaskStatus, VerifierDecision, VerifierResult, TERMINAL_STEP_STATUSES,
    TERMINAL_TASK_STATUSES, ArtifactConflict, DagPlan, DagStepSpec,
)
from .verifier import VerificationOutcome, compile_acceptance_contract

SCHEMA_VERSION = 3


class TaskStoreError(RuntimeError):
    pass


class TaskNotFoundError(TaskStoreError, KeyError):
    pass


class TaskRevisionConflictError(TaskStoreError):
    pass


class InvalidTaskTransitionError(TaskStoreError):
    pass


class LeaseLostError(TaskStoreError):
    pass


class SQLiteTaskStore:
    """Thread-safe local journal. Every state change appends an ordered event."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(str(self.database_path), check_same_thread=False, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> "SQLiteTaskStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def create_sql_investigation(
        self, *, project_id: str, principal_id: str, objective: str,
        input_snapshot: Mapping[str, Any], acceptance_contract: Mapping[str, Any] | None = None,
        capability_policy: Mapping[str, Any] | None = None, budget: Mapping[str, Any] | None = None,
        priority: int = 0, deadline_at: datetime | None = None,
    ) -> tuple[Task, Run, Step]:
        """Compatibility entry point; Phase C creates the default two-node DAG."""
        task, run, steps = self.create_dag_task(
            project_id=project_id, principal_id=principal_id, objective=objective,
            input_snapshot=input_snapshot, acceptance_contract=acceptance_contract,
            capability_policy=capability_policy, budget=budget, priority=priority,
            deadline_at=deadline_at, dag=DagPlan("dag/v1", (
                DagStepSpec("investigate", "sql_investigation", "sql_worker"),
                DagStepSpec("report", "report", "report_worker", dependencies=("investigate",)),
            ), max_replans=1),
        )
        return task, run, steps[0]

    def create_dag_task(
        self, *, project_id: str, principal_id: str, objective: str,
        input_snapshot: Mapping[str, Any], dag: DagPlan | Mapping[str, Any] | None,
        acceptance_contract: Mapping[str, Any] | None = None,
        capability_policy: Mapping[str, Any] | None = None, budget: Mapping[str, Any] | None = None,
        priority: int = 0, deadline_at: datetime | None = None,
    ) -> tuple[Task, Run, tuple[Step, ...]]:
        """Persist a task in PLANNING; explicit plans are atomically installed first."""
        now = _now()
        task_id, run_id = _id(), _id()
        contract, policy, run_budget = acceptance_contract or {}, capability_policy or {}, budget or {}
        compiled_contract = compile_acceptance_contract(contract)
        plan = _coerce_dag(dag) if dag is not None else None
        if plan is not None:
            validate_dag_plan(plan, capability_policy=policy, total_budget=run_budget)
        with self._transaction() as cx:
            cx.execute("""INSERT INTO tasks(task_id,project_id,principal_id,kind,objective,non_goals,acceptance_contract,capability_policy,budget,deadline_at,priority,status,latest_run_id,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                task_id, project_id, principal_id, "sql_investigation", objective, _json([]), _json(contract), _json(policy),
                _json(run_budget), _time(deadline_at), priority, TaskStatus.PLANNING.value, run_id, 0, _time(now), _time(now),
            ))
            cx.execute("""INSERT INTO runs(run_id,task_id,input_snapshot,version_manifest,dag_revision,status,event_sequence,pause_requested,cancel_requested,checkpoint,revision,created_at,started_at,heartbeat_at,ended_at,reserved,plan_revision,replan_count,budget_used) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                run_id, task_id, _json(input_snapshot), _json({"schema_version": SCHEMA_VERSION, "template": "sql_investigation", "acceptance_contract_version": compiled_contract.version}),
                0, TaskStatus.PLANNING.value, 0, 0, 0, None, 0, _time(now), None, None, None, None, 0, 0, _json({}),
            ))
            self._append_event(cx, task_id, run_id, "task.created", {"kind": "sql_investigation"}, 0)
            if plan is not None:
                self._install_dag_tx(cx, task_id, run_id, plan, input_snapshot, policy, now)
        snapshot = self.task_snapshot(task_id, principal_id)
        return snapshot.task, snapshot.run, snapshot.steps

    def list_tasks(self, *, project_id: str | None, principal_id: str, limit: int = 100) -> tuple[Task, ...]:
        with self._lock:
            if project_id is None:
                rows = self._connection.execute("SELECT * FROM tasks WHERE principal_id=? ORDER BY updated_at DESC LIMIT ?", (principal_id, limit)).fetchall()
            else:
                rows = self._connection.execute("SELECT * FROM tasks WHERE project_id=? AND principal_id=? ORDER BY updated_at DESC LIMIT ?", (project_id, principal_id, limit)).fetchall()
        return tuple(_task(row) for row in rows)

    def get_task(self, task_id: str, principal_id: str) -> Task:
        return _task(self._owned("tasks", "task_id", task_id, principal_id))

    def get_run(self, run_id: str, principal_id: str) -> Run:
        with self._lock:
            row = self._connection.execute("SELECT r.* FROM runs r JOIN tasks t ON t.task_id=r.task_id WHERE r.run_id=? AND t.principal_id=?", (run_id, principal_id)).fetchone()
        if row is None: raise TaskNotFoundError(run_id)
        return _run(row)

    def get_step(self, step_id: str, principal_id: str) -> Step:
        return _step(self._owned_step(step_id, principal_id))

    def get_plan(self, *, task_id: str, principal_id: str) -> DagPlan:
        task = self.get_task(task_id, principal_id)
        with self._lock:
            rows = self._connection.execute("SELECT s.* FROM steps s JOIN runs r ON r.run_id=s.run_id WHERE s.run_id=? AND s.dag_revision=r.dag_revision ORDER BY s.ordinal", (task.latest_run_id,)).fetchall()
            manifest = self._connection.execute("SELECT version_manifest FROM runs WHERE run_id=?", (task.latest_run_id,)).fetchone()
        return DagPlan("dag/v1", tuple(_spec(row) for row in rows), int((_load(manifest["version_manifest"]) or {}).get("max_replans", 0)))

    def list_artifact_conflicts(self, *, task_id: str, principal_id: str) -> tuple[ArtifactConflict, ...]:
        self.get_task(task_id, principal_id)
        with self._lock:
            rows = self._connection.execute("SELECT * FROM artifact_conflicts WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
        return tuple(_conflict(row) for row in rows)

    def run_budget(self, *, task_id: str, principal_id: str) -> Mapping[str, Any]:
        task = self.get_task(task_id, principal_id)
        with self._lock:
            run = self._connection.execute("SELECT budget_used FROM runs WHERE run_id=?", (task.latest_run_id,)).fetchone()
        return {
            "limit": dict(task.budget),
            "used": _load(run["budget_used"]) or {},
        }

    def claim_planning_task(self, *, worker_id: str, lease_seconds: int = 30) -> tuple[Run, str] | None:
        """Claim an unplanned run. Claims share the existing durable lease table."""
        now, expiry = _now(), _now() + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            cx.execute("DELETE FROM planner_claims WHERE expires_at<=?", (_time(now),))
            row = cx.execute("SELECT r.* FROM runs r JOIN tasks t ON t.task_id=r.task_id LEFT JOIN planner_claims p ON p.run_id=r.run_id WHERE r.status IN (?,?) AND t.status IN (?,?) AND p.run_id IS NULL ORDER BY r.created_at LIMIT 1", (TaskStatus.PLANNING.value, TaskStatus.REPLANNING.value, TaskStatus.PLANNING.value, TaskStatus.REPLANNING.value)).fetchone()
            if row is None:
                return None
            token = _id()
            cx.execute("INSERT INTO planner_claims(run_id,owner,token,claimed_at,expires_at) VALUES (?,?,?,?,?)", (row["run_id"], worker_id, token, _time(now), _time(expiry)))
            cx.execute("UPDATE runs SET heartbeat_at=? WHERE run_id=?", (_time(now), row["run_id"]))
        return _run(row), token

    def heartbeat_planning_claim(self, *, run_id: str, token: str, lease_seconds: int = 30) -> None:
        now, expiry = _now(), _now() + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            changed = cx.execute("UPDATE planner_claims SET expires_at=? WHERE run_id=? AND token=? AND expires_at>?", (_time(expiry), run_id, token, _time(now))).rowcount
            if changed != 1: raise LeaseLostError(run_id)
            cx.execute("UPDATE runs SET heartbeat_at=? WHERE run_id=?", (_time(now), run_id))

    def install_dag(self, *, run_id: str, plan: DagPlan | Mapping[str, Any], planner_token: str | None = None) -> Run:
        """Install a validated plan atomically and invalidate stale approval grants."""
        now = _now(); normalized = _coerce_dag(plan)
        with self._transaction() as cx:
            run = cx.execute("SELECT r.*, t.capability_policy, t.budget FROM runs r JOIN tasks t ON t.task_id=r.task_id WHERE r.run_id=?", (run_id,)).fetchone()
            if run is None: raise TaskNotFoundError(run_id)
            if run["status"] not in {TaskStatus.PLANNING.value, TaskStatus.REPLANNING.value}:
                raise InvalidTaskTransitionError("run is not accepting a plan")
            if planner_token is not None:
                claim = cx.execute("SELECT token FROM planner_claims WHERE run_id=?", (run_id,)).fetchone()
                if claim is None or claim["token"] != planner_token: raise LeaseLostError(run_id)
            validate_dag_plan(normalized, capability_policy=_load(run["capability_policy"]) or {}, total_budget=_load(run["budget"]) or {})
            cx.execute("UPDATE approvals SET status=?,decided_at=?,decision_note=? WHERE run_id=? AND status=?", (ApprovalStatus.EXPIRED.value, _time(now), "DAG revision superseded approval", run_id, ApprovalStatus.PENDING.value))
            cx.execute("UPDATE artifact_conflicts SET status='SUPERSEDED',resolved_at=? WHERE run_id=? AND status='OPEN'", (_time(now), run_id))
            cx.execute("UPDATE steps SET status=?,revision=revision+1,updated_at=? WHERE run_id=? AND status IN (?,?,?)", (StepStatus.CANCELLED.value, _time(now), run_id, StepStatus.PENDING.value, StepStatus.READY.value, StepStatus.RUNNING.value))
            self._install_dag_tx(cx, run["task_id"], run_id, normalized, _load(run["input_snapshot"]) or {}, _load(run["capability_policy"]) or {}, now)
            cx.execute("DELETE FROM planner_claims WHERE run_id=?", (run_id,))
            stored = cx.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return _run(stored)

    def _install_dag_tx(self, cx: sqlite3.Connection, task_id: str, run_id: str, plan: DagPlan, input_snapshot: Mapping[str, Any], policy: Mapping[str, Any], now: datetime) -> None:
        run = cx.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        revision = int(run["dag_revision"]) + 1
        for ordinal, spec in enumerate(plan.steps):
            status = StepStatus.READY if not spec.dependencies else StepStatus.PENDING
            cx.execute("""INSERT INTO steps(step_id,run_id,ordinal,kind,dependencies,input,capability_grant,acceptance_checks,retry_limit,timeout_seconds,side_effect_class,status,output,error,revision,created_at,updated_at,reserved,logical_key,worker_role,budget,dag_revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                _id(), run_id, revision * 1000000 + ordinal, spec.kind, _json(spec.dependencies), _json({**input_snapshot, **dict(spec.input)}), _json(spec.capability_grant or policy), _json(spec.acceptance_checks), spec.retry_limit, spec.timeout_seconds, spec.side_effect_class.value, status.value, None, None, 0, _time(now), _time(now), None, spec.logical_key, spec.worker_role, _json(spec.budget), revision,
            ))
        manifest = _load(run["version_manifest"]) or {}
        manifest["max_replans"] = plan.max_replans
        cx.execute("UPDATE runs SET dag_revision=?,plan_revision=?,version_manifest=?,status=?,revision=revision+1 WHERE run_id=?", (revision, revision, _json(manifest), TaskStatus.READY.value, run_id))
        cx.execute("UPDATE tasks SET status=?,revision=revision+1,updated_at=? WHERE task_id=?", (TaskStatus.READY.value, _time(now), task_id))
        self._append_event(cx, task_id, run_id, "dag.installed", {"dag_revision": revision, "steps": [step.logical_key for step in plan.steps]}, 0)

    def task_snapshot(self, task_id: str, principal_id: str):
        """Return the owner-isolated inspect projection used by HTTP adapters."""
        from .service import TaskSnapshot
        task = self.get_task(task_id, principal_id)
        run = self.get_run(task.latest_run_id, principal_id)
        with self._lock:
            steps = self._connection.execute("SELECT s.* FROM steps s WHERE s.run_id=? AND s.dag_revision=? ORDER BY s.ordinal", (run.run_id, run.dag_revision)).fetchall()
            attempts = self._connection.execute("SELECT a.* FROM attempts a JOIN steps s ON s.step_id=a.step_id WHERE s.run_id=? AND s.dag_revision=? ORDER BY s.ordinal,a.attempt_number", (run.run_id, run.dag_revision)).fetchall()
            approvals = self._connection.execute("SELECT a.* FROM approvals a WHERE a.task_id=? ORDER BY a.requested_at", (task_id,)).fetchall()
            side_effects = self._connection.execute("SELECT s.* FROM side_effects s WHERE s.task_id=? ORDER BY s.created_at", (task_id,)).fetchall()
            verifier_results = self._connection.execute("SELECT v.* FROM verifier_results v WHERE v.run_id=? ORDER BY v.created_at", (run.run_id,)).fetchall()
            conflicts = self._connection.execute("SELECT * FROM artifact_conflicts WHERE run_id=? ORDER BY created_at", (run.run_id,)).fetchall()
        return TaskSnapshot(task, run, tuple(_step(row) for row in steps), tuple(_attempt(row) for row in attempts), tuple(_approval(row) for row in approvals), tuple(_side_effect(row) for row in side_effects), tuple(_verifier_result(row) for row in verifier_results), tuple(_conflict(row) for row in conflicts))

    def task_snapshot_for_run(self, run_id: str):
        """Internal scheduler projection. Callers must already own the claimed lease."""
        from .service import TaskSnapshot
        with self._lock:
            task_row = self._connection.execute("SELECT t.* FROM tasks t JOIN runs r ON r.task_id=t.task_id WHERE r.run_id=?", (run_id,)).fetchone()
            run_row = self._connection.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
            steps = self._connection.execute("SELECT s.* FROM steps s JOIN runs r ON r.run_id=s.run_id WHERE s.run_id=? AND s.dag_revision=r.dag_revision ORDER BY s.ordinal", (run_id,)).fetchall()
            attempts = self._connection.execute("SELECT a.* FROM attempts a JOIN steps s ON s.step_id=a.step_id JOIN runs r ON r.run_id=s.run_id WHERE s.run_id=? AND s.dag_revision=r.dag_revision ORDER BY s.ordinal,a.attempt_number", (run_id,)).fetchall()
            verifier_results = self._connection.execute("SELECT * FROM verifier_results WHERE run_id=? ORDER BY created_at", (run_id,)).fetchall()
            # Installing a new DAG revision atomically supersedes every older
            # open conflict, so the remaining OPEN rows are exactly the
            # verifier inputs for the current revision.
            conflicts = self._connection.execute("SELECT * FROM artifact_conflicts WHERE run_id=? AND status='OPEN' ORDER BY created_at", (run_id,)).fetchall()
        if task_row is None or run_row is None:
            raise TaskNotFoundError(run_id)
        return TaskSnapshot(_task(task_row), _run(run_row), tuple(_step(row) for row in steps), tuple(_attempt(row) for row in attempts), verifier_results=tuple(_verifier_result(row) for row in verifier_results), artifact_conflicts=tuple(_conflict(row) for row in conflicts))

    def task_events(self, task_id: str, principal_id: str, after: int = 0, limit: int = 500) -> tuple[TaskEvent, ...]:
        self.get_task(task_id, principal_id)
        with self._lock:
            rows = self._connection.execute("SELECT * FROM events WHERE task_id=? AND sequence>? ORDER BY sequence LIMIT ?", (task_id, after, limit)).fetchall()
        return tuple(_event(row) for row in rows)

    def append_event_for_step(self, *, step_id: str, kind: str, payload: Mapping[str, Any]) -> TaskEvent:
        """Append a worker observation without granting callers task-wide write access.

        The step must still belong to an active run.  This is intended for an
        executor that wants to project a bounded runtime trace into the durable
        task event history.
        """
        if not kind:
            raise ValueError("event kind is required")
        with self._transaction() as cx:
            row = cx.execute("SELECT s.run_id, s.revision, r.task_id FROM steps s JOIN runs r ON r.run_id=s.run_id WHERE s.step_id=?", (step_id,)).fetchone()
            if row is None:
                raise TaskNotFoundError(step_id)
            self._append_event(cx, row["task_id"], row["run_id"], kind, payload, row["revision"])
            created = cx.execute("SELECT * FROM events WHERE run_id=? ORDER BY sequence DESC LIMIT 1", (row["run_id"],)).fetchone()
        return _event(created)

    append_step_event = append_event_for_step

    def request_pause(self, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task:
        return self._command(task_id, principal_id, expected_revision, "pause")

    def request_resume(self, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task:
        return self._command(task_id, principal_id, expected_revision, "resume")

    def request_cancel(self, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task:
        return self._command(task_id, principal_id, expected_revision, "cancel")

    def claim_ready_step(self, *, worker_id: str, lease_seconds: int = 30) -> tuple[Step, Attempt, Lease] | None:
        now, expiry = _now(), _now() + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            active_runs = cx.execute("SELECT r.run_id,r.task_id FROM runs r JOIN tasks t ON t.task_id=r.task_id WHERE r.status IN (?,?) AND t.status IN (?,?)", (TaskStatus.READY.value, TaskStatus.RUNNING.value, TaskStatus.READY.value, TaskStatus.RUNNING.value)).fetchall()
            for active in active_runs:
                self._refresh_dag_tx(cx, active["task_id"], active["run_id"], now)
            row = cx.execute("""SELECT s.*, r.task_id, r.budget_used, t.budget AS task_budget FROM steps s JOIN runs r ON r.run_id=s.run_id JOIN tasks t ON t.task_id=r.task_id
                WHERE s.status=? AND r.status IN (?,?) AND t.status IN (?,?) ORDER BY t.priority DESC, s.created_at LIMIT 1""",
                (StepStatus.READY.value, TaskStatus.READY.value, TaskStatus.RUNNING.value, TaskStatus.READY.value, TaskStatus.RUNNING.value)).fetchone()
            if row is None: return None
            reservation = _budget_reservation(_load(row["budget"]) or {})
            used, limit = _load(row["budget_used"]) or {}, _load(row["task_budget"]) or {}
            next_used = _add_budget(used, reservation)
            if _budget_exceeds(next_used, limit):
                cx.execute("UPDATE steps SET status=?,error=?,revision=revision+1,updated_at=? WHERE step_id=?", (StepStatus.FAILED.value, _json({"reason": "shared_budget_exceeded", "used": used, "reservation": reservation}), _time(now), row["step_id"]))
                cx.execute("UPDATE runs SET status=?,ended_at=?,revision=revision+1 WHERE run_id=?", (TaskStatus.FAILED.value, _time(now), row["run_id"]))
                cx.execute("UPDATE tasks SET status=?,revision=revision+1,updated_at=? WHERE task_id=?", (TaskStatus.FAILED.value, _time(now), row["task_id"]))
                self._append_event(cx, row["task_id"], row["run_id"], "budget.exceeded", {"step_id": row["step_id"], "used": used, "reservation": reservation}, 0)
                return None
            token, attempt_id, lease_id = _id(), _id(), _id()
            attempt_number = cx.execute("SELECT COUNT(*) FROM attempts WHERE step_id=?", (row["step_id"],)).fetchone()[0] + 1
            changed = cx.execute("UPDATE steps SET status=?, revision=revision+1, updated_at=? WHERE step_id=? AND status=?", (StepStatus.RUNNING.value, _time(now), row["step_id"], StepStatus.READY.value)).rowcount
            if changed != 1: return None
            cx.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (attempt_id, row["step_id"], attempt_number, worker_id, token, AttemptStatus.RUNNING.value, _time(now), _time(now), None, _json({}), None, None, None))
            cx.execute("INSERT INTO leases VALUES (?,?,?,?,?,?,?)", (lease_id, row["step_id"], attempt_id, worker_id, token, _time(expiry), _time(now)))
            cx.execute("UPDATE runs SET status=?, started_at=COALESCE(started_at,?), heartbeat_at=?, revision=revision+1 WHERE run_id=?", (TaskStatus.RUNNING.value, _time(now), _time(now), row["run_id"]))
            cx.execute("UPDATE runs SET budget_used=? WHERE run_id=?", (_json(next_used), row["run_id"]))
            cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.RUNNING.value, _time(now), row["task_id"]))
            self._append_event(cx, row["task_id"], row["run_id"], "step.leased", {"step_id": row["step_id"], "attempt_id": attempt_id, "worker_id": worker_id}, row["revision"] + 1)
            step = cx.execute("SELECT * FROM steps WHERE step_id=?", (row["step_id"],)).fetchone()
            execution_step = self._execution_step(cx, step)
        return execution_step, self._attempt_by_id(attempt_id), Lease(lease_id, row["step_id"], attempt_id, worker_id, token, expiry, now)

    def _execution_step(self, cx: sqlite3.Connection, row: sqlite3.Row) -> Step:
        step = _step(row)
        dependencies = _load(row["dependencies"]) or []
        if not dependencies:
            return step
        dependency_rows = cx.execute("SELECT logical_key,output FROM steps WHERE run_id=? AND logical_key IN (%s)" % ",".join("?" for _ in dependencies), (row["run_id"], *dependencies)).fetchall()
        outputs = {dependency["logical_key"]: _load(dependency["output"]) or {} for dependency in dependency_rows}
        evidence = tuple(dict.fromkeys(ref for output in outputs.values() for ref in (output.get("evidence_refs", ()) if isinstance(output, Mapping) else ())))
        return replace(step, input={**dict(step.input), "dependency_outputs": outputs, "dependency_evidence_refs": evidence})

    def _refresh_dag_tx(self, cx: sqlite3.Connection, task_id: str, run_id: str, now: datetime) -> None:
        """Advance dependency gates. Keys are plan-local, never physical step ids."""
        rows = cx.execute("SELECT step_id,logical_key,dependencies,status FROM steps WHERE run_id=? AND dag_revision=(SELECT dag_revision FROM runs WHERE run_id=?)", (run_id, run_id)).fetchall()
        state = {row["logical_key"]: row["status"] for row in rows}
        for row in rows:
            if row["status"] != StepStatus.PENDING.value:
                continue
            deps = _load(row["dependencies"]) or []
            dependency_states = [state.get(dep) for dep in deps]
            if any(status in {StepStatus.FAILED.value, StepStatus.CANCELLED.value, StepStatus.UNKNOWN.value} for status in dependency_states):
                cx.execute("UPDATE steps SET status=?,error=?,revision=revision+1,updated_at=? WHERE step_id=?", (StepStatus.CANCELLED.value, _json({"reason": "dependency_unavailable", "dependencies": deps}), _time(now), row["step_id"]))
                self._append_event(cx, task_id, run_id, "step.cancelled", {"step_id": row["step_id"], "reason": "dependency_unavailable"}, 0)
            elif all(status == StepStatus.SUCCEEDED.value for status in dependency_states):
                cx.execute("UPDATE steps SET status=?,revision=revision+1,updated_at=? WHERE step_id=?", (StepStatus.READY.value, _time(now), row["step_id"]))
                self._append_event(cx, task_id, run_id, "step.ready", {"step_id": row["step_id"]}, 0)

    def heartbeat(self, *, step_id: str, attempt_id: str, lease_token: str, lease_seconds: int = 30) -> Lease:
        now, expiry = _now(), _now() + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            row = self._valid_lease(cx, step_id, attempt_id, lease_token, now)
            cx.execute("UPDATE leases SET expires_at=?, heartbeat_at=? WHERE attempt_id=?", (_time(expiry), _time(now), attempt_id))
            cx.execute("UPDATE attempts SET heartbeat_at=? WHERE attempt_id=?", (_time(now), attempt_id))
            cx.execute("UPDATE runs SET heartbeat_at=? WHERE run_id=?", (_time(now), row["run_id"]))
            return Lease(row["lease_id"], step_id, attempt_id, row["owner"], lease_token, expiry, now)

    def complete_attempt(self, *, step_id: str, attempt_id: str, lease_token: str, output: Mapping[str, Any] | None = None, usage: Mapping[str, Any] | None = None) -> Step:
        return self._finish_attempt(step_id, attempt_id, lease_token, AttemptStatus.SUCCEEDED, output, usage, None)

    def record_verifier_decision(self, *, run_id: str, outcome: VerificationOutcome, verification_token: str | None = None) -> VerifierResult:
        """Persist a verifier outcome and perform the only success transition."""
        now = _now()
        with self._transaction() as cx:
            row = cx.execute("SELECT r.*, t.status AS task_status FROM runs r JOIN tasks t ON t.task_id=r.task_id WHERE r.run_id=?", (run_id,)).fetchone()
            if row is None:
                raise TaskNotFoundError(run_id)
            if row["status"] != TaskStatus.VERIFYING.value:
                raise InvalidTaskTransitionError("run is not verifying")
            if verification_token is not None:
                claim = cx.execute("SELECT token FROM verifier_claims WHERE run_id=?", (run_id,)).fetchone()
                if claim is None or claim["token"] != verification_token:
                    raise LeaseLostError(run_id)
            result_id = _id()
            cx.execute(
                "INSERT INTO verifier_results VALUES (?,?,?,?,?,?,?,?)",
                (result_id, row["task_id"], run_id, outcome.decision.value, outcome.contract_version, _json(outcome.checks), outcome.reason, _time(now)),
            )
            if outcome.decision is VerifierDecision.PASS:
                target = TaskStatus.SUCCEEDED
            elif outcome.decision is VerifierDecision.NEED_MORE_EVIDENCE:
                target = TaskStatus.WAITING_INPUT
            elif outcome.decision is VerifierDecision.REPLAN:
                manifest = _load(row["version_manifest"]) or {}
                target = TaskStatus.REPLANNING if row["replan_count"] < int(manifest.get("max_replans", 0)) else TaskStatus.FAILED
            elif outcome.decision is VerifierDecision.WAITING_INPUT:
                target = TaskStatus.WAITING_INPUT
            else:
                target = TaskStatus.FAILED
            ended_at = _time(now) if target in TERMINAL_TASK_STATUSES else None
            cx.execute("UPDATE runs SET status=?, ended_at=COALESCE(?, ended_at), replan_count=replan_count+?, revision=revision+1 WHERE run_id=?", (target.value, ended_at, int(outcome.decision is VerifierDecision.REPLAN and target is TaskStatus.REPLANNING), run_id))
            cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (target.value, _time(now), row["task_id"]))
            self._append_event(cx, row["task_id"], run_id, "verifier.decided", {"decision": outcome.decision.value, "reason": outcome.reason}, row["revision"] + 1)
            cx.execute("DELETE FROM verifier_claims WHERE run_id=?", (run_id,))
            stored = cx.execute("SELECT * FROM verifier_results WHERE verifier_result_id=?", (result_id,)).fetchone()
        return _verifier_result(stored)

    def claim_verifying_run(self, *, worker_id: str, lease_seconds: int = 30) -> tuple[Run, str] | None:
        """Lease one verification pass so restart recovery cannot duplicate it."""
        now = _now()
        expires_at = now + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            cx.execute("DELETE FROM verifier_claims WHERE expires_at<=?", (_time(now),))
            row = cx.execute(
                "SELECT r.* FROM runs r JOIN tasks t ON t.task_id=r.task_id "
                "LEFT JOIN verifier_claims c ON c.run_id=r.run_id "
                "WHERE r.status=? AND t.status=? AND c.run_id IS NULL ORDER BY r.created_at LIMIT 1",
                (TaskStatus.VERIFYING.value, TaskStatus.VERIFYING.value),
            ).fetchone()
            if row is None:
                return None
            token = _id()
            cx.execute("INSERT INTO verifier_claims VALUES (?,?,?,?,?)", (row["run_id"], worker_id, token, _time(now), _time(expires_at)))
        return _run(row), token

    def heartbeat_verifier_claim(self, *, run_id: str, token: str, lease_seconds: int = 30) -> None:
        now, expiry = _now(), _now() + timedelta(seconds=lease_seconds)
        with self._transaction() as cx:
            changed = cx.execute("UPDATE verifier_claims SET expires_at=? WHERE run_id=? AND token=? AND expires_at>?", (_time(expiry), run_id, token, _time(now))).rowcount
            if changed != 1: raise LeaseLostError(run_id)
            cx.execute("UPDATE runs SET heartbeat_at=? WHERE run_id=?", (_time(now), run_id))

    def list_approvals(self, *, task_id: str, principal_id: str) -> tuple[Approval, ...]:
        self.get_task(task_id, principal_id)
        with self._lock:
            rows = self._connection.execute("SELECT * FROM approvals WHERE task_id=? ORDER BY requested_at", (task_id,)).fetchall()
        return tuple(_approval(row) for row in rows)

    def request_approval(self, *, task_id: str, principal_id: str, step_id: str, action_fingerprint: str, expires_at: datetime | None = None) -> Approval:
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            step = cx.execute("SELECT s.* FROM steps s JOIN runs r ON r.run_id=s.run_id WHERE s.step_id=? AND r.run_id=?", (step_id, task["latest_run_id"])).fetchone()
            if step is None:
                raise TaskNotFoundError(step_id)
            run = cx.execute("SELECT * FROM runs WHERE run_id=?", (task["latest_run_id"],)).fetchone()
            existing = cx.execute("SELECT * FROM approvals WHERE task_id=? AND run_id=? AND dag_revision=? AND step_id=? AND action_fingerprint=? AND status=?", (task_id, run["run_id"], run["dag_revision"], step_id, action_fingerprint, ApprovalStatus.PENDING.value)).fetchone()
            if existing is not None:
                return _approval(existing)
            approval_id = _id()
            cx.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (approval_id, task_id, run["run_id"], run["dag_revision"], step_id, action_fingerprint, ApprovalStatus.PENDING.value, _time(now), None, None, _time(expires_at), None))
            cx.execute("UPDATE runs SET status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.WAITING_APPROVAL.value, run["run_id"]))
            cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.WAITING_APPROVAL.value, _time(now), task_id))
            self._append_event(cx, task_id, run["run_id"], "approval.requested", {"approval_id": approval_id, "step_id": step_id}, task["revision"] + 1)
            row = cx.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
        return _approval(row)

    def decide_approval(self, *, task_id: str, approval_id: str, principal_id: str, approved: bool, note: str | None = None, expected_revision: int | None = None) -> Approval:
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            if expected_revision is not None and task["revision"] != expected_revision:
                raise TaskRevisionConflictError(task_id)
            approval = cx.execute("SELECT * FROM approvals WHERE approval_id=? AND task_id=?", (approval_id, task_id)).fetchone()
            if approval is None:
                raise TaskNotFoundError(approval_id)
            if approval["status"] != ApprovalStatus.PENDING.value:
                return _approval(approval)
            run = cx.execute("SELECT * FROM runs WHERE run_id=?", (approval["run_id"],)).fetchone()
            status = ApprovalStatus.EXPIRED if approval["dag_revision"] != run["dag_revision"] or (approval["expires_at"] and _parse_time(approval["expires_at"]) <= now) else (ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED)
            cx.execute("UPDATE approvals SET status=?, decided_at=?, decided_by=?, decision_note=? WHERE approval_id=?", (status.value, _time(now), principal_id, note, approval_id))
            if status is ApprovalStatus.APPROVED:
                cx.execute("UPDATE runs SET status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.READY.value, run["run_id"]))
                cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.READY.value, _time(now), task_id))
            elif status is ApprovalStatus.REJECTED:
                cx.execute("UPDATE runs SET status=?, ended_at=?, revision=revision+1 WHERE run_id=?", (TaskStatus.FAILED.value, _time(now), run["run_id"]))
                cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.FAILED.value, _time(now), task_id))
            self._append_event(cx, task_id, run["run_id"], "approval.decided", {"approval_id": approval_id, "status": status.value}, task["revision"] + 1)
            row = cx.execute("SELECT * FROM approvals WHERE approval_id=?", (approval_id,)).fetchone()
        return _approval(row)

    def fail_attempt(self, *, step_id: str, attempt_id: str, lease_token: str, status: AttemptStatus, error: Mapping[str, Any], usage: Mapping[str, Any] | None = None) -> Step:
        if status not in {AttemptStatus.FAILED_RETRYABLE, AttemptStatus.FAILED_FINAL, AttemptStatus.DENIED, AttemptStatus.UNKNOWN}:
            raise ValueError("invalid attempt failure status")
        return self._finish_attempt(step_id, attempt_id, lease_token, status, None, usage, error)

    def recover_expired_leases(self) -> int:
        now = _now(); count = 0
        with self._transaction() as cx:
            rows = cx.execute("SELECT l.*, s.run_id, r.task_id, s.side_effect_class FROM leases l JOIN steps s ON s.step_id=l.step_id JOIN runs r ON r.run_id=s.run_id WHERE l.expires_at < ?", (_time(now),)).fetchall()
            for row in rows:
                next_status = StepStatus.UNKNOWN if row["side_effect_class"] != SideEffectClass.READ_ONLY.value else StepStatus.READY
                attempt_status = AttemptStatus.UNKNOWN if next_status is StepStatus.UNKNOWN else AttemptStatus.EXPIRED
                cx.execute("UPDATE attempts SET status=?, finished_at=?, error=? WHERE attempt_id=? AND status=?", (attempt_status.value, _time(now), _json({"reason": "lease_expired"}), row["attempt_id"], AttemptStatus.RUNNING.value))
                cx.execute("UPDATE steps SET status=?, revision=revision+1, updated_at=? WHERE step_id=? AND status=?", (next_status.value, _time(now), row["step_id"], StepStatus.RUNNING.value))
                cx.execute("DELETE FROM leases WHERE lease_id=?", (row["lease_id"],))
                if next_status is StepStatus.UNKNOWN:
                    cx.execute("UPDATE runs SET status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.RECONCILING.value, row["run_id"]))
                    cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.RECONCILING.value, _time(now), row["task_id"]))
                self._append_event(cx, row["task_id"], row["run_id"], "lease.recovered", {"step_id": row["step_id"], "outcome": next_status.value}, 0)
                count += 1
        return count

    def prepare_side_effect(
        self,
        *,
        task_id: str,
        principal_id: str,
        step_id: str,
        action: Mapping[str, Any],
        attempt_id: str | None = None,
    ) -> SideEffect:
        """Durably reserve a write action before a Tool Gateway executes it."""
        now = _now()
        action_fingerprint = action_fingerprint_for(action)
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            run = cx.execute("SELECT * FROM runs WHERE run_id=?", (task["latest_run_id"],)).fetchone()
            step = cx.execute("SELECT * FROM steps WHERE step_id=? AND run_id=?", (step_id, run["run_id"])).fetchone()
            if step is None:
                raise TaskNotFoundError(step_id)
            if step["side_effect_class"] == SideEffectClass.READ_ONLY.value:
                raise ValueError("read-only steps cannot prepare side effects")
            approval = cx.execute(
                "SELECT approval_id FROM approvals WHERE task_id=? AND run_id=? AND dag_revision=? AND step_id=? AND action_fingerprint=? AND status=?",
                (task_id, run["run_id"], run["dag_revision"], step_id, action_fingerprint, ApprovalStatus.APPROVED.value),
            ).fetchone()
            if approval is None:
                raise InvalidTaskTransitionError("an approved current-revision approval is required before a write action")
            key = idempotency_key_for(task_id=task_id, run_id=run["run_id"], dag_revision=run["dag_revision"], step_id=step_id, action_fingerprint=action_fingerprint)
            existing = cx.execute("SELECT * FROM side_effects WHERE idempotency_key=?", (key,)).fetchone()
            if existing is not None:
                return _side_effect(existing)
            effect_id = _id()
            cx.execute("INSERT INTO side_effects VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (effect_id, task_id, run["run_id"], step_id, attempt_id, key, action_fingerprint, SideEffectStatus.PREPARED.value, None, None, _time(now), _time(now), None, None))
            self._append_event(cx, task_id, run["run_id"], "side_effect.prepared", {"side_effect_id": effect_id, "step_id": step_id, "idempotency_key": key}, step["revision"])
            row = cx.execute("SELECT * FROM side_effects WHERE side_effect_id=?", (effect_id,)).fetchone()
        return _side_effect(row)

    def list_side_effects(self, *, task_id: str, principal_id: str) -> tuple[SideEffect, ...]:
        self.get_task(task_id, principal_id)
        with self._lock:
            rows = self._connection.execute("SELECT * FROM side_effects WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
        return tuple(_side_effect(row) for row in rows)

    def mark_side_effect_result(
        self,
        *,
        task_id: str,
        principal_id: str,
        side_effect_id: str,
        status: SideEffectStatus,
        receipt: Mapping[str, Any] | None = None,
        error: Mapping[str, Any] | None = None,
    ) -> SideEffect:
        if status not in {SideEffectStatus.SUCCEEDED, SideEffectStatus.FAILED, SideEffectStatus.UNKNOWN}:
            raise ValueError("side effect result must be SUCCEEDED, FAILED, or UNKNOWN")
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            effect = cx.execute("SELECT * FROM side_effects WHERE side_effect_id=? AND task_id=?", (side_effect_id, task_id)).fetchone()
            if effect is None:
                raise TaskNotFoundError(side_effect_id)
            current = SideEffectStatus(effect["status"])
            if current is status:
                return _side_effect(effect)
            if current is not SideEffectStatus.PREPARED:
                raise InvalidTaskTransitionError("side effect result may only advance from PREPARED")
            cx.execute("UPDATE side_effects SET status=?, receipt=?, error=?, updated_at=? WHERE side_effect_id=?", (status.value, _json(receipt) if receipt is not None else None, _json(error) if error is not None else None, _time(now), side_effect_id))
            if status is SideEffectStatus.UNKNOWN:
                cx.execute("UPDATE runs SET status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.RECONCILING.value, effect["run_id"]))
                cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.RECONCILING.value, _time(now), task_id))
            self._append_event(cx, task_id, effect["run_id"], "side_effect.result", {"side_effect_id": side_effect_id, "status": status.value}, task["revision"] + 1)
            row = cx.execute("SELECT * FROM side_effects WHERE side_effect_id=?", (side_effect_id,)).fetchone()
        return _side_effect(row)

    def resolve_reconciliation(
        self,
        *,
        task_id: str,
        principal_id: str,
        side_effect_id: str,
        resolved_status: SideEffectStatus,
        resolution: Mapping[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> SideEffect:
        """Human reconciliation is the only route out of UNKNOWN write state."""
        if resolved_status not in {SideEffectStatus.SUCCEEDED, SideEffectStatus.FAILED}:
            raise ValueError("reconciliation must resolve to SUCCEEDED or FAILED")
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            if expected_revision is not None and task["revision"] != expected_revision:
                raise TaskRevisionConflictError(task_id)
            effect = cx.execute("SELECT * FROM side_effects WHERE side_effect_id=? AND task_id=?", (side_effect_id, task_id)).fetchone()
            if effect is None:
                raise TaskNotFoundError(side_effect_id)
            if effect["status"] not in {SideEffectStatus.UNKNOWN.value, SideEffectStatus.RECONCILING.value}:
                raise InvalidTaskTransitionError("side effect is not awaiting reconciliation")
            cx.execute("UPDATE side_effects SET status=?, receipt=?, updated_at=?, resolved_by=?, resolution=? WHERE side_effect_id=?", (resolved_status.value, _json(resolution) if resolution is not None else None, _time(now), principal_id, _json(resolution) if resolution is not None else None, side_effect_id))
            step_status = StepStatus.SUCCEEDED if resolved_status is SideEffectStatus.SUCCEEDED else StepStatus.FAILED
            cx.execute("UPDATE steps SET status=?, revision=revision+1, updated_at=? WHERE step_id=? AND status=?", (step_status.value, _time(now), effect["step_id"], StepStatus.UNKNOWN.value))
            self._append_event(cx, task_id, effect["run_id"], "side_effect.reconciled", {"side_effect_id": side_effect_id, "status": resolved_status.value}, task["revision"] + 1)
            self._settle_run(cx, task_id, effect["run_id"], now)
            row = cx.execute("SELECT * FROM side_effects WHERE side_effect_id=?", (side_effect_id,)).fetchone()
        return _side_effect(row)

    def _finish_attempt(self, step_id: str, attempt_id: str, lease_token: str, status: AttemptStatus, output: Mapping[str, Any] | None, usage: Mapping[str, Any] | None, error: Mapping[str, Any] | None) -> Step:
        now = _now()
        with self._transaction() as cx:
            row = self._valid_lease(cx, step_id, attempt_id, lease_token, now)
            if status is AttemptStatus.SUCCEEDED: next_step = StepStatus.SUCCEEDED
            elif (
                status is AttemptStatus.FAILED_RETRYABLE
                and row["side_effect_class"] == SideEffectClass.READ_ONLY.value
                and row["attempt_number"] <= row["retry_limit"]
            ):
                next_step = StepStatus.READY
            elif status is AttemptStatus.UNKNOWN: next_step = StepStatus.UNKNOWN
            else: next_step = StepStatus.FAILED
            cx.execute("UPDATE attempts SET status=?, finished_at=?, usage=?, output=?, error=? WHERE attempt_id=?", (status.value, _time(now), _json(usage or {}), _json(output) if output is not None else None, _json(error) if error is not None else None, attempt_id))
            cx.execute("DELETE FROM leases WHERE attempt_id=?", (attempt_id,))
            cx.execute("UPDATE steps SET status=?, output=?, error=?, revision=revision+1, updated_at=? WHERE step_id=?", (next_step.value, _json(output) if output is not None else None, _json(error) if error is not None else None, _time(now), step_id))
            if next_step is StepStatus.SUCCEEDED and output is not None:
                self._record_artifact_conflicts_tx(cx, row["task_id"], row["run_id"], step_id, output, now)
            self._append_event(cx, row["task_id"], row["run_id"], "step.completed" if next_step is StepStatus.SUCCEEDED else "step.failed", {"step_id": step_id, "attempt_id": attempt_id, "status": status.value}, 0)
            if status is AttemptStatus.UNKNOWN and row["side_effect_class"] != SideEffectClass.READ_ONLY.value:
                cx.execute("UPDATE runs SET status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.RECONCILING.value, row["run_id"]))
                cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.RECONCILING.value, _time(now), row["task_id"]))
                self._append_event(cx, row["task_id"], row["run_id"], "side_effect.reconcile_required", {"step_id": step_id, "attempt_id": attempt_id}, 0)
            else:
                self._settle_run(cx, row["task_id"], row["run_id"], now)
            result = cx.execute("SELECT * FROM steps WHERE step_id=?", (step_id,)).fetchone()
        return _step(result)

    def _settle_run(self, cx: sqlite3.Connection, task_id: str, run_id: str, now: datetime) -> None:
        statuses = {row[0] for row in cx.execute("SELECT s.status FROM steps s JOIN runs r ON r.run_id=s.run_id WHERE s.run_id=? AND s.dag_revision=r.dag_revision", (run_id,)).fetchall()}
        if statuses and statuses <= {StepStatus.SUCCEEDED.value}:
            final = TaskStatus.VERIFYING
        elif StepStatus.UNKNOWN.value in statuses:
            final = TaskStatus.RECONCILING
        elif StepStatus.FAILED.value in statuses or StepStatus.CANCELLED.value in statuses:
            final = TaskStatus.FAILED
        else: return
        ended_at = _time(now) if final in TERMINAL_TASK_STATUSES else None
        cx.execute("UPDATE runs SET status=?, ended_at=?, revision=revision+1 WHERE run_id=?", (final.value, ended_at, run_id))
        cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (final.value, _time(now), task_id))
        event_kind = "run.verifying" if final is TaskStatus.VERIFYING else ("run.reconciling" if final is TaskStatus.RECONCILING else "run.completed")
        self._append_event(cx, task_id, run_id, event_kind, {"status": final.value}, 0)

    def _record_artifact_conflicts_tx(self, cx: sqlite3.Connection, task_id: str, run_id: str, step_id: str, output: Mapping[str, Any], now: datetime) -> None:
        artifacts = output.get("artifacts", ())
        if isinstance(artifacts, Mapping): artifacts = [{"key": key, "ref": value} for key, value in artifacts.items()]
        if not isinstance(artifacts, (list, tuple)): return
        for artifact in artifacts:
            if not isinstance(artifact, Mapping): continue
            key = artifact.get("key") or artifact.get("name")
            ref = artifact.get("ref") or artifact.get("artifact_id") or artifact.get("id")
            if not key or ref is None: continue
            revision = cx.execute("SELECT dag_revision FROM steps WHERE step_id=?", (step_id,)).fetchone()[0]
            prior = cx.execute("SELECT step_id,output FROM steps WHERE run_id=? AND dag_revision=? AND step_id<>? AND status=?", (run_id, revision, step_id, StepStatus.SUCCEEDED.value)).fetchall()
            candidates = [{"step_id": step_id, "ref": ref}]
            for candidate in prior:
                value = _load(candidate["output"]) or {}
                values = value.get("artifacts", {}) if isinstance(value, Mapping) else {}
                old = values.get(key) if isinstance(values, Mapping) else next((entry.get("ref") for entry in values if isinstance(entry, Mapping) and entry.get("key") == key), None)
                if old is not None and old != ref: candidates.append({"step_id": candidate["step_id"], "ref": old})
            if len(candidates) > 1:
                existing = cx.execute("SELECT conflict_id FROM artifact_conflicts WHERE run_id=? AND artifact_key=? AND status='OPEN'", (run_id, str(key))).fetchone()
                if existing is None:
                    cx.execute("INSERT INTO artifact_conflicts(conflict_id,task_id,run_id,artifact_key,candidate_step_ids,candidates,status,created_at,resolved_at) VALUES (?,?,?,?,?,?,?,?,?)", (_id(), task_id, run_id, str(key), _json([item["step_id"] for item in candidates]), _json(candidates), "OPEN", _time(now), None))
                    self._append_event(cx, task_id, run_id, "artifact.conflict", {"artifact_key": key, "candidates": candidates}, 0)

    def expire_approvals(self) -> int:
        """Mark expired approvals durably while preserving WAITING_APPROVAL state."""
        now = _now()
        with self._transaction() as cx:
            rows = cx.execute("SELECT * FROM approvals WHERE status=? AND expires_at IS NOT NULL AND expires_at<=?", (ApprovalStatus.PENDING.value, _time(now))).fetchall()
            for approval in rows:
                cx.execute("UPDATE approvals SET status=?, decided_at=?, decision_note=? WHERE approval_id=?", (ApprovalStatus.EXPIRED.value, _time(now), "approval expired", approval["approval_id"]))
                self._append_event(cx, approval["task_id"], approval["run_id"], "approval.expired", {"approval_id": approval["approval_id"]}, 0)
        return len(rows)

    def advance_dag_revision(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> Run:
        """Start a plan revision and invalidate approvals bound to the old plan."""
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            if expected_revision is not None and task["revision"] != expected_revision:
                raise TaskRevisionConflictError(task_id)
            run = cx.execute("SELECT * FROM runs WHERE run_id=?", (task["latest_run_id"],)).fetchone()
            if run["status"] in {status.value for status in TERMINAL_TASK_STATUSES}:
                raise InvalidTaskTransitionError("cannot revise a terminal run")
            cx.execute("UPDATE approvals SET status=?, decided_at=?, decision_note=? WHERE run_id=? AND status=?", (ApprovalStatus.EXPIRED.value, _time(now), "DAG revision superseded approval", run["run_id"], ApprovalStatus.PENDING.value))
            cx.execute("UPDATE runs SET dag_revision=dag_revision+1, status=?, revision=revision+1 WHERE run_id=?", (TaskStatus.REPLANNING.value, run["run_id"]))
            cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (TaskStatus.REPLANNING.value, _time(now), task_id))
            self._append_event(cx, task_id, run["run_id"], "dag.revised", {"dag_revision": run["dag_revision"] + 1}, task["revision"] + 1)
            row = cx.execute("SELECT * FROM runs WHERE run_id=?", (run["run_id"],)).fetchone()
        return _run(row)

    def rerun(self, *, task_id: str, principal_id: str, expected_revision: int | None = None):
        """Create a fresh PLANNING run without mutating historical attempts or evidence."""
        now = _now()
        with self._transaction() as cx:
            task = self._owned_tx(cx, task_id, principal_id)
            if expected_revision is not None and task["revision"] != expected_revision: raise TaskRevisionConflictError(task_id)
            if TaskStatus(task["status"]) not in TERMINAL_TASK_STATUSES:
                raise InvalidTaskTransitionError("only a terminal task can be rerun")
            prior = cx.execute("SELECT * FROM runs WHERE run_id=?", (task["latest_run_id"],)).fetchone()
            run_id = _id()
            cx.execute("INSERT INTO runs(run_id,task_id,input_snapshot,version_manifest,dag_revision,status,event_sequence,pause_requested,cancel_requested,checkpoint,revision,created_at,started_at,heartbeat_at,ended_at,reserved,plan_revision,replan_count,budget_used) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (run_id, task_id, prior["input_snapshot"], prior["version_manifest"], 0, TaskStatus.PLANNING.value, 0, 0, 0, None, 0, _time(now), None, None, None, None, 0, 0, _json({})))
            cx.execute("UPDATE tasks SET latest_run_id=?,status=?,revision=revision+1,updated_at=? WHERE task_id=?", (run_id, TaskStatus.PLANNING.value, _time(now), task_id))
            self._append_event(cx, task_id, run_id, "run.rerun", {"previous_run_id": prior["run_id"]}, task["revision"] + 1)
        return self.task_snapshot(task_id, principal_id)

    def _command(self, task_id: str, principal_id: str, expected_revision: int | None, command: str) -> Task:
        now = _now()
        with self._transaction() as cx:
            row = self._owned_tx(cx, task_id, principal_id)
            if expected_revision is not None and row["revision"] != expected_revision: raise TaskRevisionConflictError(task_id)
            current = TaskStatus(row["status"])
            if command == "pause": target = TaskStatus.PAUSED
            elif command == "resume": target = TaskStatus.READY
            else: target = TaskStatus.CANCELLED
            if current is target or (command == "resume" and current is TaskStatus.READY): return _task(row)
            if current in TERMINAL_TASK_STATUSES: raise InvalidTaskTransitionError(f"cannot {command} terminal task")
            if command == "pause" and current not in {TaskStatus.READY, TaskStatus.RUNNING}: raise InvalidTaskTransitionError("task is not pausable")
            if command == "resume" and current is not TaskStatus.PAUSED: raise InvalidTaskTransitionError("task is not paused")
            if command == "pause":
                cx.execute("UPDATE attempts SET status=?, finished_at=?, error=? WHERE attempt_id IN (SELECT attempt_id FROM leases WHERE step_id IN (SELECT step_id FROM steps WHERE run_id=?)) AND status=?", (AttemptStatus.EXPIRED.value, _time(now), _json({"reason": "task_paused"}), row["latest_run_id"], AttemptStatus.RUNNING.value))
                cx.execute("UPDATE steps SET status=?, revision=revision+1, updated_at=? WHERE run_id=? AND status=?", (StepStatus.READY.value, _time(now), row["latest_run_id"], StepStatus.RUNNING.value))
                cx.execute("DELETE FROM leases WHERE step_id IN (SELECT step_id FROM steps WHERE run_id=?)", (row["latest_run_id"],))
            if command == "cancel":
                cx.execute("UPDATE runs SET cancel_requested=1 WHERE run_id=?", (row["latest_run_id"],))
                cx.execute("UPDATE steps SET status=? WHERE run_id=? AND status IN (?,?)", (StepStatus.CANCELLED.value, row["latest_run_id"], StepStatus.READY.value, StepStatus.PENDING.value))
                cx.execute("UPDATE attempts SET status=?, finished_at=?, error=? WHERE attempt_id IN (SELECT attempt_id FROM leases WHERE step_id IN (SELECT step_id FROM steps WHERE run_id=?)) AND status=?", (AttemptStatus.EXPIRED.value, _time(now), _json({"reason": "task_cancelled"}), row["latest_run_id"], AttemptStatus.RUNNING.value))
                cx.execute("DELETE FROM leases WHERE step_id IN (SELECT step_id FROM steps WHERE run_id=?)", (row["latest_run_id"],))
            cx.execute("UPDATE tasks SET status=?, revision=revision+1, updated_at=? WHERE task_id=?", (target.value, _time(now), task_id))
            cx.execute("UPDATE runs SET status=?, pause_requested=? WHERE run_id=?", (target.value, int(command == "pause"), row["latest_run_id"]))
            self._append_event(cx, task_id, row["latest_run_id"], f"task.{command}d", {"status": target.value}, row["revision"] + 1)
            row = cx.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        return _task(row)

    def _valid_lease(self, cx: sqlite3.Connection, step_id: str, attempt_id: str, token: str, now: datetime) -> sqlite3.Row:
        row = cx.execute("SELECT l.*, s.run_id, s.side_effect_class, s.retry_limit, a.attempt_number, r.task_id, t.status AS task_status FROM leases l JOIN steps s ON s.step_id=l.step_id JOIN attempts a ON a.attempt_id=l.attempt_id JOIN runs r ON r.run_id=s.run_id JOIN tasks t ON t.task_id=r.task_id WHERE l.step_id=? AND l.attempt_id=? AND l.token=?", (step_id, attempt_id, token)).fetchone()
        if row is None or _parse_time(row["expires_at"]) <= now or row["task_status"] in {status.value for status in TERMINAL_TASK_STATUSES}: raise LeaseLostError(step_id)
        return row

    def _append_event(self, cx: sqlite3.Connection, task_id: str, run_id: str, kind: str, payload: Mapping[str, Any], revision: int) -> None:
        sequence = cx.execute("SELECT event_sequence FROM runs WHERE run_id=?", (run_id,)).fetchone()[0] + 1
        cx.execute("UPDATE runs SET event_sequence=? WHERE run_id=?", (sequence, run_id))
        cx.execute("INSERT INTO events VALUES (?,?,?,?,?,?,?,?)", (_id(), task_id, run_id, sequence, kind, _json(payload), revision, _time(_now())))

    def _migrate(self) -> None:
        with self._lock:
            cx = self._connection
            cx.execute("CREATE TABLE IF NOT EXISTS agent_tasks_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            found = cx.execute("SELECT value FROM agent_tasks_meta WHERE key='schema_version'").fetchone()
            version = int(found[0]) if found else 0
            if version > SCHEMA_VERSION:
                raise TaskStoreError("agent task database is newer than this runtime")
            cx.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, principal_id TEXT NOT NULL, kind TEXT NOT NULL, objective TEXT NOT NULL, non_goals TEXT NOT NULL, acceptance_contract TEXT NOT NULL, capability_policy TEXT NOT NULL, budget TEXT NOT NULL, deadline_at TEXT, priority INTEGER NOT NULL, status TEXT NOT NULL, latest_run_id TEXT NOT NULL, revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id), input_snapshot TEXT NOT NULL, version_manifest TEXT NOT NULL, dag_revision INTEGER NOT NULL, status TEXT NOT NULL, event_sequence INTEGER NOT NULL, pause_requested INTEGER NOT NULL, cancel_requested INTEGER NOT NULL, checkpoint TEXT, revision INTEGER NOT NULL, created_at TEXT NOT NULL, started_at TEXT, heartbeat_at TEXT, ended_at TEXT, reserved TEXT);
                CREATE TABLE IF NOT EXISTS steps (step_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id), ordinal INTEGER NOT NULL, kind TEXT NOT NULL, dependencies TEXT NOT NULL, input TEXT NOT NULL, capability_grant TEXT NOT NULL, acceptance_checks TEXT NOT NULL, retry_limit INTEGER NOT NULL, timeout_seconds INTEGER NOT NULL, side_effect_class TEXT NOT NULL, status TEXT NOT NULL, output TEXT, error TEXT, revision INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, reserved TEXT, UNIQUE(run_id, ordinal));
                CREATE TABLE IF NOT EXISTS attempts (attempt_id TEXT PRIMARY KEY, step_id TEXT NOT NULL REFERENCES steps(step_id), attempt_number INTEGER NOT NULL, worker_id TEXT NOT NULL, lease_token TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, heartbeat_at TEXT NOT NULL, finished_at TEXT, usage TEXT NOT NULL, output TEXT, error TEXT, reserved TEXT, UNIQUE(step_id, attempt_number));
                CREATE TABLE IF NOT EXISTS leases (lease_id TEXT PRIMARY KEY, step_id TEXT NOT NULL UNIQUE REFERENCES steps(step_id), attempt_id TEXT NOT NULL UNIQUE REFERENCES attempts(attempt_id), owner TEXT NOT NULL, token TEXT NOT NULL UNIQUE, expires_at TEXT NOT NULL, heartbeat_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id), run_id TEXT NOT NULL REFERENCES runs(run_id), sequence INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, state_revision INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(run_id, sequence));
                CREATE INDEX IF NOT EXISTS agent_tasks_owner_idx ON tasks(project_id, principal_id, updated_at DESC);
                CREATE INDEX IF NOT EXISTS agent_steps_ready_idx ON steps(status, created_at);
                CREATE INDEX IF NOT EXISTS agent_leases_expiry_idx ON leases(expires_at);
            """)
            cx.execute("CREATE TABLE IF NOT EXISTS verifier_claims (run_id TEXT PRIMARY KEY REFERENCES runs(run_id), owner TEXT NOT NULL, token TEXT NOT NULL UNIQUE, claimed_at TEXT NOT NULL, expires_at TEXT NOT NULL)")
            cx.execute("CREATE INDEX IF NOT EXISTS agent_verifier_claims_expiry_idx ON verifier_claims(expires_at)")
            if version < 2:
                self._migrate_v1_to_v2(cx)
            if version < 3:
                self._migrate_v2_to_v3(cx)
            cx.execute("INSERT INTO agent_tasks_meta(key, value) VALUES ('schema_version', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(SCHEMA_VERSION),))

    def _migrate_v1_to_v2(self, cx: sqlite3.Connection) -> None:
        """Add Phase-B tables without rewriting or dropping Phase-A journal rows."""
        cx.executescript("""
            CREATE TABLE IF NOT EXISTS approvals (
                approval_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
                run_id TEXT NOT NULL REFERENCES runs(run_id), dag_revision INTEGER NOT NULL,
                step_id TEXT NOT NULL REFERENCES steps(step_id), action_fingerprint TEXT NOT NULL,
                status TEXT NOT NULL, requested_at TEXT NOT NULL, decided_at TEXT,
                decided_by TEXT, expires_at TEXT, decision_note TEXT
            );
            CREATE TABLE IF NOT EXISTS side_effects (
                side_effect_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
                run_id TEXT NOT NULL REFERENCES runs(run_id), step_id TEXT NOT NULL REFERENCES steps(step_id),
                attempt_id TEXT, idempotency_key TEXT NOT NULL UNIQUE, action_fingerprint TEXT NOT NULL,
                status TEXT NOT NULL, receipt TEXT, error TEXT, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, resolved_by TEXT, resolution TEXT
            );
            CREATE TABLE IF NOT EXISTS verifier_results (
                verifier_result_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id),
                run_id TEXT NOT NULL REFERENCES runs(run_id), decision TEXT NOT NULL,
                contract_version TEXT NOT NULL, checks TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS verifier_claims (
                run_id TEXT PRIMARY KEY REFERENCES runs(run_id), owner TEXT NOT NULL,
                token TEXT NOT NULL UNIQUE, claimed_at TEXT NOT NULL, expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS agent_approvals_owner_idx ON approvals(task_id, status, requested_at);
            CREATE INDEX IF NOT EXISTS agent_side_effects_owner_idx ON side_effects(task_id, status, updated_at);
            CREATE INDEX IF NOT EXISTS agent_verifier_results_run_idx ON verifier_results(run_id, created_at);
            CREATE INDEX IF NOT EXISTS agent_verifier_claims_expiry_idx ON verifier_claims(expires_at);
        """)

    def _migrate_v2_to_v3(self, cx: sqlite3.Connection) -> None:
        """Append-only migration: old v1/v2 rows remain valid single-node plans."""
        for statement in (
            "ALTER TABLE runs ADD COLUMN plan_revision INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE runs ADD COLUMN replan_count INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE runs ADD COLUMN budget_used TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE steps ADD COLUMN logical_key TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE steps ADD COLUMN worker_role TEXT NOT NULL DEFAULT 'sql_worker'",
            "ALTER TABLE steps ADD COLUMN budget TEXT NOT NULL DEFAULT '{}'",
            "ALTER TABLE steps ADD COLUMN dag_revision INTEGER NOT NULL DEFAULT 1",
        ):
            try:
                cx.execute(statement)
            except sqlite3.OperationalError as error:
                if "duplicate column name" not in str(error).lower(): raise
        cx.execute("UPDATE steps SET logical_key=CASE WHEN logical_key='' THEN 'legacy_' || ordinal ELSE logical_key END")
        cx.executescript("""
            CREATE TABLE IF NOT EXISTS planner_claims (run_id TEXT PRIMARY KEY REFERENCES runs(run_id), owner TEXT NOT NULL, token TEXT NOT NULL UNIQUE, claimed_at TEXT NOT NULL, expires_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS artifact_conflicts (conflict_id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES tasks(task_id), run_id TEXT NOT NULL REFERENCES runs(run_id), artifact_key TEXT NOT NULL, candidate_step_ids TEXT NOT NULL, candidates TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, resolved_at TEXT);
            CREATE INDEX IF NOT EXISTS agent_planner_claims_expiry_idx ON planner_claims(expires_at);
            CREATE INDEX IF NOT EXISTS agent_steps_dag_ready_idx ON steps(run_id, dag_revision, status, logical_key);
            CREATE INDEX IF NOT EXISTS agent_artifact_conflicts_run_idx ON artifact_conflicts(run_id, status);
        """)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
            except BaseException:
                self._connection.execute("ROLLBACK"); raise
            else: self._connection.execute("COMMIT")

    def _owned(self, table: str, key: str, value: str, principal_id: str) -> sqlite3.Row:
        with self._lock:
            row = self._connection.execute(f"SELECT x.* FROM {table} x JOIN tasks t ON t.task_id=CASE WHEN '{table}'='tasks' THEN x.task_id ELSE (SELECT r.task_id FROM runs r WHERE r.run_id=x.run_id) END WHERE x.{key}=? AND t.principal_id=?", (value, principal_id)).fetchone()
        if row is None: raise TaskNotFoundError(value)
        return row

    def _owned_step(self, step_id: str, principal_id: str) -> sqlite3.Row:
        with self._lock:
            row = self._connection.execute("SELECT s.* FROM steps s JOIN runs r ON r.run_id=s.run_id JOIN tasks t ON t.task_id=r.task_id WHERE s.step_id=? AND t.principal_id=?", (step_id, principal_id)).fetchone()
        if row is None: raise TaskNotFoundError(step_id)
        return row

    def _owned_tx(self, cx: sqlite3.Connection, task_id: str, principal_id: str) -> sqlite3.Row:
        row = cx.execute("SELECT * FROM tasks WHERE task_id=? AND principal_id=?", (task_id, principal_id)).fetchone()
        if row is None: raise TaskNotFoundError(task_id)
        return row

    def _attempt_by_id(self, attempt_id: str) -> Attempt:
        with self._lock:
            return _attempt(self._connection.execute("SELECT * FROM attempts WHERE attempt_id=?", (attempt_id,)).fetchone())


def action_fingerprint_for(action: Mapping[str, Any]) -> str:
    return hashlib.sha256(_json(action).encode("utf-8")).hexdigest()


def idempotency_key_for(*, task_id: str, run_id: str, dag_revision: int, step_id: str, action_fingerprint: str) -> str:
    material = {"task_id": task_id, "run_id": run_id, "dag_revision": dag_revision, "step_id": step_id, "action_fingerprint": action_fingerprint}
    return hashlib.sha256(_json(material).encode("utf-8")).hexdigest()


def _id() -> str: return uuid.uuid4().hex
def _now() -> datetime: return datetime.now(timezone.utc)
def _time(value: datetime | None) -> str | None: return value.isoformat() if value else None
def _parse_time(value: str) -> datetime: return datetime.fromisoformat(value)
def _json(value: Any) -> str: return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
def _load(value: str | None) -> Any: return json.loads(value) if value else None
def _task(r: sqlite3.Row) -> Task: return Task(r["task_id"], r["project_id"], r["principal_id"], r["kind"], r["objective"], tuple(_load(r["non_goals"])), _load(r["acceptance_contract"]), _load(r["capability_policy"]), _load(r["budget"]), _parse_time(r["deadline_at"]) if r["deadline_at"] else None, r["priority"], TaskStatus(r["status"]), r["latest_run_id"], r["revision"], _parse_time(r["created_at"]), _parse_time(r["updated_at"]))
def _run(r: sqlite3.Row) -> Run: return Run(r["run_id"], r["task_id"], _load(r["input_snapshot"]), _load(r["version_manifest"]), r["dag_revision"], TaskStatus(r["status"]), r["event_sequence"], bool(r["pause_requested"]), bool(r["cancel_requested"]), _load(r["checkpoint"]), r["revision"], _parse_time(r["created_at"]), _parse_time(r["started_at"]) if r["started_at"] else None, _parse_time(r["heartbeat_at"]) if r["heartbeat_at"] else None, _parse_time(r["ended_at"]) if r["ended_at"] else None, None, None, r["plan_revision"] if "plan_revision" in r.keys() else 0, r["replan_count"] if "replan_count" in r.keys() else 0, _load(r["budget_used"]) if "budget_used" in r.keys() else {})
def _step(r: sqlite3.Row) -> Step: return Step(r["step_id"], r["run_id"], r["ordinal"], r["kind"], tuple(_load(r["dependencies"])), _load(r["input"]), _load(r["capability_grant"]), _load(r["acceptance_checks"]), r["retry_limit"], r["timeout_seconds"], SideEffectClass(r["side_effect_class"]), StepStatus(r["status"]), _load(r["output"]), _load(r["error"]), r["revision"], _parse_time(r["created_at"]), _parse_time(r["updated_at"]), r["logical_key"] if "logical_key" in r.keys() else f"legacy_{r['ordinal']}", r["worker_role"] if "worker_role" in r.keys() else "sql_worker", _load(r["budget"]) if "budget" in r.keys() else {})
def _attempt(r: sqlite3.Row) -> Attempt: return Attempt(r["attempt_id"], r["step_id"], r["attempt_number"], r["worker_id"], r["lease_token"], AttemptStatus(r["status"]), _parse_time(r["started_at"]), _parse_time(r["heartbeat_at"]), _parse_time(r["finished_at"]) if r["finished_at"] else None, _load(r["usage"]), _load(r["output"]), _load(r["error"]))
def _event(r: sqlite3.Row) -> TaskEvent: return TaskEvent(r["event_id"], r["task_id"], r["run_id"], r["sequence"], r["kind"], _load(r["payload"]), r["state_revision"], _parse_time(r["created_at"]))
def _approval(r: sqlite3.Row) -> Approval: return Approval(r["approval_id"], r["task_id"], r["run_id"], r["dag_revision"], r["step_id"], r["action_fingerprint"], ApprovalStatus(r["status"]), _parse_time(r["requested_at"]), _parse_time(r["decided_at"]) if r["decided_at"] else None, r["decided_by"], _parse_time(r["expires_at"]) if r["expires_at"] else None, r["decision_note"])
def _side_effect(r: sqlite3.Row) -> SideEffect: return SideEffect(r["side_effect_id"], r["task_id"], r["run_id"], r["step_id"], r["attempt_id"], r["idempotency_key"], r["action_fingerprint"], SideEffectStatus(r["status"]), _load(r["receipt"]), _load(r["error"]), _parse_time(r["created_at"]), _parse_time(r["updated_at"]), r["resolved_by"])
def _verifier_result(r: sqlite3.Row) -> VerifierResult: return VerifierResult(r["verifier_result_id"], r["task_id"], r["run_id"], VerifierDecision(r["decision"]), r["contract_version"], _load(r["checks"]), r["reason"], _parse_time(r["created_at"]))
def _conflict(r: sqlite3.Row) -> ArtifactConflict: return ArtifactConflict(r["conflict_id"], r["task_id"], r["run_id"], r["artifact_key"], tuple(_load(r["candidate_step_ids"])), tuple(_load(r["candidates"])), r["status"], _parse_time(r["created_at"]), _parse_time(r["resolved_at"]) if r["resolved_at"] else None)
def _spec(r: sqlite3.Row) -> DagStepSpec: return DagStepSpec(r["logical_key"], r["kind"], r["worker_role"], tuple(_load(r["dependencies"])), _load(r["input"]), _load(r["capability_grant"]), _load(r["acceptance_checks"]), r["retry_limit"], r["timeout_seconds"], SideEffectClass(r["side_effect_class"]), _load(r["budget"]))

def _coerce_dag(value: DagPlan | Mapping[str, Any]) -> DagPlan:
    if isinstance(value, DagPlan): return value
    if not isinstance(value, Mapping): raise ValueError("dag must be a DagPlan or mapping")
    raw_steps = value.get("steps")
    if not isinstance(raw_steps, (list, tuple)): raise ValueError("dag.steps must be a sequence")
    steps: list[DagStepSpec] = []
    for raw in raw_steps:
        if not isinstance(raw, Mapping): raise ValueError("dag step must be an object")
        try: effect = SideEffectClass(str(raw.get("side_effect_class", SideEffectClass.READ_ONLY.value)))
        except ValueError as error: raise ValueError("invalid side_effect_class") from error
        key = raw.get("logical_key", raw.get("key"))
        steps.append(DagStepSpec(str(key) if key is not None else "", str(raw.get("kind", "")), str(raw.get("worker_role", "")), tuple(raw.get("dependencies", ())), dict(raw.get("input", {})), dict(raw.get("capability_grant", {})), dict(raw.get("acceptance_checks", {})), int(raw.get("retry_limit", 0)), int(raw.get("timeout_seconds", 300)), effect, dict(raw.get("budget", {}))))
    return DagPlan(str(value.get("version", "dag/v1")), tuple(steps), int(value.get("max_replans", 0)))

def validate_dag_plan(plan: DagPlan, *, capability_policy: Mapping[str, Any], total_budget: Mapping[str, Any]) -> None:
    if plan.version != "dag/v1" or not plan.steps: raise ValueError("dag/v1 requires at least one step")
    keys = [step.logical_key for step in plan.steps]
    if any(not key for key in keys) or len(keys) != len(set(keys)): raise ValueError("DAG step logical keys must be unique and non-empty")
    available_roles = capability_policy.get("worker_roles")
    for step in plan.steps:
        if not step.kind or not step.worker_role: raise ValueError("every DAG step requires kind and worker_role")
        if any(dep not in keys for dep in step.dependencies): raise ValueError("DAG dependencies must reference existing logical keys")
        if step.logical_key in step.dependencies or step.retry_limit < 0 or step.timeout_seconds < 1: raise ValueError("invalid DAG step configuration")
        if available_roles is not None and step.worker_role not in available_roles: raise ValueError("worker_role is not allowed by capability policy")
        if not isinstance(step.capability_grant, Mapping) or not isinstance(step.budget, Mapping): raise ValueError("capability and budget must be objects")
    graph = {step.logical_key: set(step.dependencies) for step in plan.steps}
    visiting, visited = set(), set()
    def visit(key: str) -> None:
        if key in visiting: raise ValueError("DAG must be acyclic")
        if key in visited: return
        visiting.add(key)
        for parent in graph[key]: visit(parent)
        visiting.remove(key); visited.add(key)
    for key in graph: visit(key)
    if plan.max_replans < 0: raise ValueError("max_replans must be non-negative")
    total = _add_budget({}, *(_budget_reservation(step.budget) for step in plan.steps))
    if _budget_exceeds(total, total_budget): raise ValueError("DAG reserved budget exceeds task budget")

def _budget_reservation(budget: Mapping[str, Any]) -> dict[str, float]:
    return {"steps": float(budget.get("steps", 1)), "tool": float(budget.get("tool", budget.get("tools", 0))), "model": float(budget.get("model", 0))}
def _add_budget(base: Mapping[str, Any], *deltas: Mapping[str, Any]) -> dict[str, float]:
    merged = {str(key): float(value) for key, value in base.items()}
    for delta in deltas:
        for key, value in delta.items(): merged[str(key)] = merged.get(str(key), 0.0) + float(value)
    return merged
def _budget_exceeds(used: Mapping[str, Any], limit: Mapping[str, Any]) -> bool:
    aliases = {"tool": "tools"}
    return any(float(value) > float(limit.get(key, limit.get(aliases.get(key, key), float("inf")))) for key, value in used.items())
