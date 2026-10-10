"""Bounded role-aware scheduler for durable DAG task execution."""
from __future__ import annotations
import asyncio
import inspect
import uuid
from collections.abc import Awaitable, Callable, Mapping
from typing import Protocol
from .models import AttemptStatus, DagPlan, DagStepSpec, Run, Step, StepExecutionResult, VerifierDecision
from .store import SQLiteTaskStore
from .verifier import DeterministicVerifier, TaskVerifier, VerificationOutcome

StepExecutor = Callable[[Step], Awaitable[StepExecutionResult] | StepExecutionResult]

class TaskPlanner(Protocol):
    def plan(self, run: Run) -> DagPlan | Mapping[str, object] | Awaitable[DagPlan | Mapping[str, object]]: ...

class DefaultTaskPlanner:
    """Safe local planner; composition roots can inject a constrained model planner."""
    def plan(self, run: Run) -> DagPlan:
        return DagPlan("dag/v1", (
            DagStepSpec("investigate", "sql_investigation", "sql_worker"),
            DagStepSpec("report", "report", "report_worker", dependencies=("investigate",)),
        ), max_replans=1)

class WorkerRegistry:
    def __init__(self, workers: Mapping[str, StepExecutor] | None = None, *, role_concurrency: Mapping[str, int] | None = None) -> None:
        self._workers = dict(workers or {})
        self._limits = {role: int(limit) for role, limit in (role_concurrency or {}).items()}
        if any(limit < 1 for limit in self._limits.values()): raise ValueError("role concurrency must be positive")
    def executor_for(self, role: str) -> StepExecutor | None: return self._workers.get(role)
    def limit_for(self, role: str, default: int) -> int: return self._limits.get(role, default)

class DurableScheduler:
    def __init__(self, store: SQLiteTaskStore, executor: StepExecutor | None = None, *, worker_registry: WorkerRegistry | None = None, planner: TaskPlanner | None = None, verifier: TaskVerifier | None = None, worker_id: str | None = None, max_concurrency: int = 2, role_concurrency: Mapping[str, int] | None = None, lease_seconds: int = 30) -> None:
        if max_concurrency < 1: raise ValueError("max_concurrency must be positive")
        self._store, self._legacy_executor = store, executor
        self._registry = worker_registry or WorkerRegistry(role_concurrency=role_concurrency)
        self._planner, self._verifier = planner or DefaultTaskPlanner(), verifier or DeterministicVerifier()
        self.worker_id, self.lease_seconds, self._max_concurrency = worker_id or f"local-{uuid.uuid4().hex}", lease_seconds, max_concurrency
        self._sem = asyncio.Semaphore(max_concurrency); self._role_sems: dict[str, asyncio.Semaphore] = {}; self._inflight: set[asyncio.Task[None]] = set()

    async def tick(self) -> int:
        self._store.recover_expired_leases(); self._store.expire_approvals(); started = 0
        while len(self._inflight) < self._max_concurrency:
            claimed_plan = self._store.claim_planning_task(worker_id=self.worker_id, lease_seconds=self.lease_seconds)
            if claimed_plan is not None:
                run, token = claimed_plan; self._spawn(self._plan(run, token)); started += 1; continue
            verification = self._store.claim_verifying_run(worker_id=self.worker_id, lease_seconds=self.lease_seconds)
            if verification is not None:
                run, token = verification; self._spawn(self._verify_run(run.run_id, token)); started += 1; continue
            claim = self._store.claim_ready_step(worker_id=self.worker_id, lease_seconds=self.lease_seconds)
            if claim is None: break
            step, attempt, lease = claim
            if self._registry.executor_for(step.worker_role) is None and self._legacy_executor is None:
                self._store.fail_attempt(step_id=step.step_id, attempt_id=attempt.attempt_id, lease_token=lease.token, status=AttemptStatus.FAILED_FINAL, error={"reason": "no_worker_for_role", "role": step.worker_role}); continue
            self._spawn(self._execute(step, attempt.attempt_id, lease.token)); started += 1
        return started

    def _spawn(self, awaitable: Awaitable[None]) -> None:
        future = asyncio.create_task(awaitable); self._inflight.add(future); future.add_done_callback(self._inflight.discard)
    async def drain(self) -> None:
        if self._inflight: await asyncio.gather(*tuple(self._inflight), return_exceptions=True)

    async def _plan(self, run: Run, token: str) -> None:
        heartbeat = asyncio.create_task(self._claim_heartbeat("planner", run.run_id, token))
        try:
            plan = self._planner.plan(run)
            if inspect.isawaitable(plan): plan = await plan
            self._store.install_dag(run_id=run.run_id, plan=plan, planner_token=token)
        except Exception: return
        finally:
            heartbeat.cancel()
            try: await heartbeat
            except asyncio.CancelledError: pass

    async def _execute(self, step: Step, attempt_id: str, token: str) -> None:
        role_sem = self._role_sems.setdefault(step.worker_role, asyncio.Semaphore(self._registry.limit_for(step.worker_role, self._max_concurrency)))
        # The durable lease starts at claim time, so heartbeat also covers queueing
        # behind a role-specific limit rather than only active executor work.
        heartbeat = asyncio.create_task(self._heartbeat(step.step_id, attempt_id, token))
        try:
            async with self._sem, role_sem:
                try:
                    runner = self._registry.executor_for(step.worker_role) or self._legacy_executor
                    assert runner is not None
                    result = runner(step)
                    if inspect.isawaitable(result): result = await asyncio.wait_for(result, timeout=step.timeout_seconds)
                    if result.status is AttemptStatus.SUCCEEDED:
                        output = dict(result.output or {})
                        if result.evidence_refs:
                            existing = output.get("evidence_refs", ())
                            output["evidence_refs"] = list(dict.fromkeys([*(existing if isinstance(existing, (list, tuple)) else ()), *result.evidence_refs]))
                        self._store.complete_attempt(step_id=step.step_id, attempt_id=attempt_id, lease_token=token, output=output, usage=result.usage)
                    else: self._store.fail_attempt(step_id=step.step_id, attempt_id=attempt_id, lease_token=token, status=result.status, error=result.error or {"reason": result.status.value}, usage=result.usage)
                except asyncio.TimeoutError:
                    try: self._store.fail_attempt(step_id=step.step_id, attempt_id=attempt_id, lease_token=token, status=AttemptStatus.FAILED_RETRYABLE, error={"reason": "step_timeout", "timeout_seconds": step.timeout_seconds})
                    except Exception: pass
                except Exception as error:
                    try: self._store.fail_attempt(step_id=step.step_id, attempt_id=attempt_id, lease_token=token, status=AttemptStatus.FAILED_RETRYABLE, error={"reason": "executor_exception", "message": str(error)})
                    except Exception: pass
        finally:
            heartbeat.cancel()
            try: await heartbeat
            except asyncio.CancelledError: pass

    async def _verify_run(self, run_id: str, token: str) -> None:
        heartbeat = asyncio.create_task(self._claim_heartbeat("verifier", run_id, token))
        try:
            snapshot = self._store.task_snapshot_for_run(run_id)
            try:
                supports_conflicts = "conflicts" in inspect.signature(self._verifier.verify).parameters
                if snapshot.artifact_conflicts and not supports_conflicts:
                    outcome = DeterministicVerifier().verify(contract=snapshot.task.acceptance_contract, steps=snapshot.steps, conflicts=snapshot.artifact_conflicts)
                elif supports_conflicts:
                    outcome = self._verifier.verify(contract=snapshot.task.acceptance_contract, steps=snapshot.steps, conflicts=snapshot.artifact_conflicts)
                else:
                    outcome = self._verifier.verify(contract=snapshot.task.acceptance_contract, steps=snapshot.steps)
                if inspect.isawaitable(outcome): outcome = await outcome
            except Exception as error: outcome = VerificationOutcome(VerifierDecision.FAIL, "verifier-error/v1", {"verifier": {"passed": False, "error": str(error)}}, "verifier execution failed")
            self._store.record_verifier_decision(run_id=run_id, outcome=outcome, verification_token=token)
        except Exception: return
        finally:
            heartbeat.cancel()
            try: await heartbeat
            except asyncio.CancelledError: pass

    async def _claim_heartbeat(self, kind: str, run_id: str, token: str) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.lease_seconds / 3))
            if kind == "planner":
                self._store.heartbeat_planning_claim(run_id=run_id, token=token, lease_seconds=self.lease_seconds)
            else:
                self._store.heartbeat_verifier_claim(run_id=run_id, token=token, lease_seconds=self.lease_seconds)

    async def _heartbeat(self, step_id: str, attempt_id: str, token: str) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.lease_seconds / 3)); self._store.heartbeat(step_id=step_id, attempt_id=attempt_id, lease_token=token, lease_seconds=self.lease_seconds)

class Supervisor:
    def __init__(self, scheduler: DurableScheduler) -> None: self._scheduler = scheduler
    async def run_once(self) -> int: return await self._scheduler.tick()
    async def shutdown(self) -> None: await self._scheduler.drain()
