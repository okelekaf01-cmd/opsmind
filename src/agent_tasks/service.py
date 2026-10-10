"""Application-facing command/query service for durable Agent Tasks."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

from .models import Approval, ArtifactConflict, DagPlan, SideEffect, SideEffectStatus, Run, Step, Task, TaskEvent, VerifierResult
from .store import SQLiteTaskStore


@dataclass(frozen=True)
class TaskSnapshot:
    task: Task
    run: Run
    steps: tuple[Step, ...]
    attempts: tuple[Any, ...] = ()
    approvals: tuple[Approval, ...] = ()
    side_effects: tuple[SideEffect, ...] = ()
    verifier_results: tuple[VerifierResult, ...] = ()
    artifact_conflicts: tuple[ArtifactConflict, ...] = ()


class TaskService:
    def __init__(self, store: SQLiteTaskStore) -> None: self._store = store

    def create_sql_investigation(self, *, project_id: str, principal_id: str, objective: str, input_snapshot: Mapping[str, Any], acceptance_contract: Mapping[str, Any] | None = None, capability_policy: Mapping[str, Any] | None = None, budget: Mapping[str, Any] | None = None, priority: int = 0, deadline_at: datetime | None = None) -> TaskSnapshot:
        task, _, _ = self._store.create_sql_investigation(project_id=project_id, principal_id=principal_id, objective=objective, input_snapshot=input_snapshot, acceptance_contract=acceptance_contract, capability_policy=capability_policy, budget=budget, priority=priority, deadline_at=deadline_at)
        return self._store.task_snapshot(task.task_id, principal_id)

    def create_dag_task(self, *, project_id: str, principal_id: str, objective: str, input_snapshot: Mapping[str, Any], dag: DagPlan | Mapping[str, Any] | None = None, acceptance_contract: Mapping[str, Any] | None = None, capability_policy: Mapping[str, Any] | None = None, budget: Mapping[str, Any] | None = None, priority: int = 0, deadline_at: datetime | None = None) -> TaskSnapshot:
        task, run, _ = self._store.create_dag_task(project_id=project_id, principal_id=principal_id, objective=objective, input_snapshot=input_snapshot, dag=dag, acceptance_contract=acceptance_contract, capability_policy=capability_policy, budget=budget, priority=priority, deadline_at=deadline_at)
        return self._store.task_snapshot(task.task_id, principal_id)

    def list(self, *, principal_id: str, project_id: str | None = None, limit: int = 100) -> tuple[Task, ...]: return self._store.list_tasks(project_id=project_id, principal_id=principal_id, limit=limit)
    def list_for_principal(self, *, principal_id: str, limit: int = 100) -> tuple[Task, ...]: return self.list(principal_id=principal_id, limit=limit)
    def get(self, *, task_id: str, principal_id: str) -> TaskSnapshot: return self._store.task_snapshot(task_id, principal_id)
    def task_detail(self, *, task_id: str, principal_id: str) -> TaskSnapshot: return self.get(task_id=task_id, principal_id=principal_id)
    def get_plan(self, *, task_id: str, principal_id: str) -> DagPlan: return self._store.get_plan(task_id=task_id, principal_id=principal_id)
    def list_artifact_conflicts(self, *, task_id: str, principal_id: str) -> tuple[ArtifactConflict, ...]: return self._store.list_artifact_conflicts(task_id=task_id, principal_id=principal_id)
    def run_budget(self, *, task_id: str, principal_id: str) -> Mapping[str, Any]: return self._store.run_budget(task_id=task_id, principal_id=principal_id)
    def events(self, *, task_id: str, principal_id: str, after: int = 0, limit: int = 500) -> tuple[TaskEvent, ...]: return self._store.task_events(task_id, principal_id, after, limit)
    def pause(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task: return self._store.request_pause(task_id, principal_id, expected_revision)
    def resume(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task: return self._store.request_resume(task_id, principal_id, expected_revision)
    def cancel(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> Task: return self._store.request_cancel(task_id, principal_id, expected_revision)
    def list_approvals(self, *, task_id: str, principal_id: str) -> tuple[Approval, ...]: return self._store.list_approvals(task_id=task_id, principal_id=principal_id)
    def decide_approval(self, *, task_id: str, approval_id: str, principal_id: str, approved: bool, reason: str | None = None, note: str | None = None, expected_revision: int | None = None) -> Approval: return self._store.decide_approval(task_id=task_id, approval_id=approval_id, principal_id=principal_id, approved=approved, note=reason if reason is not None else note, expected_revision=expected_revision)
    def list_side_effects(self, *, task_id: str, principal_id: str) -> tuple[SideEffect, ...]: return self._store.list_side_effects(task_id=task_id, principal_id=principal_id)
    def reconcile_side_effect(self, *, task_id: str, side_effect_id: str, principal_id: str, resolved_status: SideEffectStatus | None = None, resolution: Mapping[str, Any] | None = None, receipt: Mapping[str, Any] | None = None, expected_revision: int | None = None) -> SideEffect:
        target = resolved_status or SideEffectStatus.SUCCEEDED
        payload = resolution if resolution is not None else receipt
        return self._store.resolve_reconciliation(task_id=task_id, principal_id=principal_id, side_effect_id=side_effect_id, resolved_status=target, resolution=payload, expected_revision=expected_revision)
    def advance_dag_revision(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> Run: return self._store.advance_dag_revision(task_id=task_id, principal_id=principal_id, expected_revision=expected_revision)
    def rerun(self, *, task_id: str, principal_id: str, expected_revision: int | None = None) -> TaskSnapshot: return self._store.rerun(task_id=task_id, principal_id=principal_id, expected_revision=expected_revision)
