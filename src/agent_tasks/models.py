"""Public domain types for the durable DAG Agent Task runtime."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping


class TaskStatus(str, Enum):
    CREATED = "CREATED"
    PLANNING = "PLANNING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    WAITING_INPUT = "WAITING_INPUT"
    VERIFYING = "VERIFYING"
    REPLANNING = "REPLANNING"
    RECONCILING = "RECONCILING"
    PAUSED = "PAUSED"
    CANCELLING = "CANCELLING"
    SUCCEEDED = "SUCCEEDED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


class StepStatus(str, Enum):
    PENDING = "PENDING"
    READY = "READY"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


class AttemptStatus(str, Enum):
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED_RETRYABLE = "FAILED_RETRYABLE"
    FAILED_FINAL = "FAILED_FINAL"
    DENIED = "DENIED"
    UNKNOWN = "UNKNOWN"
    EXPIRED = "EXPIRED"


class VerifierDecision(str, Enum):
    PASS = "PASS"
    NEED_MORE_EVIDENCE = "NEED_MORE_EVIDENCE"
    REPLAN = "REPLAN"
    WAITING_INPUT = "WAITING_INPUT"
    FAIL = "FAIL"


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class SideEffectStatus(str, Enum):
    PREPARED = "PREPARED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    RECONCILING = "RECONCILING"


class SideEffectClass(str, Enum):
    READ_ONLY = "READ_ONLY"
    IDEMPOTENT_WRITE = "IDEMPOTENT_WRITE"
    NON_IDEMPOTENT_WRITE = "NON_IDEMPOTENT_WRITE"


@dataclass(frozen=True)
class DagStepSpec:
    """A versioned, independently schedulable node in a task plan."""

    logical_key: str
    kind: str
    worker_role: str
    dependencies: tuple[str, ...] = ()
    input: Mapping[str, Any] = field(default_factory=dict)
    capability_grant: Mapping[str, Any] = field(default_factory=dict)
    acceptance_checks: Mapping[str, Any] = field(default_factory=dict)
    retry_limit: int = 0
    timeout_seconds: int = 300
    side_effect_class: SideEffectClass = SideEffectClass.READ_ONLY
    budget: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DagPlan:
    """Immutable DAG proposal. Validation happens before it enters the journal."""

    version: str
    steps: tuple[DagStepSpec, ...]
    max_replans: int = 0


TERMINAL_TASK_STATUSES = frozenset({TaskStatus.SUCCEEDED, TaskStatus.CANCELLED, TaskStatus.FAILED})
TERMINAL_STEP_STATUSES = frozenset({StepStatus.SUCCEEDED, StepStatus.FAILED, StepStatus.CANCELLED, StepStatus.UNKNOWN})


@dataclass(frozen=True)
class Task:
    task_id: str
    project_id: str
    principal_id: str
    kind: str
    objective: str
    non_goals: tuple[str, ...]
    acceptance_contract: Mapping[str, Any]
    capability_policy: Mapping[str, Any]
    budget: Mapping[str, Any]
    deadline_at: datetime | None
    priority: int
    status: TaskStatus
    latest_run_id: str
    revision: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Run:
    run_id: str
    task_id: str
    input_snapshot: Mapping[str, Any]
    version_manifest: Mapping[str, Any]
    dag_revision: int
    status: TaskStatus
    event_sequence: int
    pause_requested: bool
    cancel_requested: bool
    checkpoint: Mapping[str, Any] | None
    revision: int
    created_at: datetime
    started_at: datetime | None
    heartbeat_at: datetime | None
    ended_at: datetime | None
    planner_claimed_at: datetime | None = None
    planner_owner: str | None = None
    plan_revision: int = 0
    replan_count: int = 0
    budget_used: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Step:
    step_id: str
    run_id: str
    ordinal: int
    kind: str
    dependencies: tuple[str, ...]
    input: Mapping[str, Any]
    capability_grant: Mapping[str, Any]
    acceptance_checks: Mapping[str, Any]
    retry_limit: int
    timeout_seconds: int
    side_effect_class: SideEffectClass
    status: StepStatus
    output: Mapping[str, Any] | None
    error: Mapping[str, Any] | None
    revision: int
    created_at: datetime
    updated_at: datetime
    logical_key: str = ""
    worker_role: str = "sql_worker"
    budget: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Attempt:
    attempt_id: str
    step_id: str
    attempt_number: int
    worker_id: str
    lease_token: str
    status: AttemptStatus
    started_at: datetime
    heartbeat_at: datetime
    finished_at: datetime | None
    usage: Mapping[str, Any]
    output: Mapping[str, Any] | None
    error: Mapping[str, Any] | None


@dataclass(frozen=True)
class Lease:
    lease_id: str
    step_id: str
    attempt_id: str
    owner: str
    token: str
    expires_at: datetime
    heartbeat_at: datetime


@dataclass(frozen=True)
class TaskEvent:
    event_id: str
    task_id: str
    run_id: str
    sequence: int
    kind: str
    payload: Mapping[str, Any]
    state_revision: int
    created_at: datetime


@dataclass(frozen=True)
class StepExecutionResult:
    """Result returned by an injected scheduler executor."""

    status: AttemptStatus
    output: Mapping[str, Any] | None = None
    evidence_refs: tuple[str, ...] = ()
    usage: Mapping[str, Any] = field(default_factory=dict)
    error: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Approval:
    approval_id: str
    task_id: str
    run_id: str
    dag_revision: int
    step_id: str
    action_fingerprint: str
    status: ApprovalStatus
    requested_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    expires_at: datetime | None
    decision_note: str | None


@dataclass(frozen=True)
class SideEffect:
    side_effect_id: str
    task_id: str
    run_id: str
    step_id: str
    attempt_id: str | None
    idempotency_key: str
    action_fingerprint: str
    status: SideEffectStatus
    receipt: Mapping[str, Any] | None
    error: Mapping[str, Any] | None
    created_at: datetime
    updated_at: datetime
    resolved_by: str | None = None


@dataclass(frozen=True)
class VerifierResult:
    verifier_result_id: str
    task_id: str
    run_id: str
    decision: VerifierDecision
    contract_version: str
    checks: Mapping[str, Any]
    reason: str | None
    created_at: datetime


@dataclass(frozen=True)
class ArtifactConflict:
    conflict_id: str
    task_id: str
    run_id: str
    artifact_key: str
    candidate_step_ids: tuple[str, ...]
    candidates: tuple[Mapping[str, Any], ...]
    status: str
    created_at: datetime
    resolved_at: datetime | None = None
