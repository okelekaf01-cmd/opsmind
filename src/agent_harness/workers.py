"""Bounded specialist workers for the Agent Harness.

Workers are deliberately tools of one orchestrator.  They receive a narrow,
structured projection instead of a parent conversation and can only reach
effectful dependencies through a capability-reduced :class:`ToolManifest`.
This module contains no model client or global State writer.
"""

from __future__ import annotations

import hashlib
import json
import math
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, FrozenSet, Mapping, Optional, Protocol, Sequence, Tuple, runtime_checkable

from src.agent_harness.protocol import ArtifactRef
from src.agent_harness.tools import (
    Capability,
    CapabilityGrant,
    ToolGateway,
    ToolObservation,
    ToolRequest,
    ToolSpec,
)


class WorkerRole(str, Enum):
    """Roles proposed by Stage 7; none are enabled by default."""

    SCHEMA_SCOUT = "schema_scout"
    CLAIM_VERIFIER = "claim_verifier"
    WAREHOUSE_ARCHITECT = "warehouse_architect"
    BUILD_VERIFIER = "build_verifier"


class WorkerResultStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"
    BUDGET_EXHAUSTED = "budget_exhausted"
    DISABLED = "disabled"


def _require_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _require_non_negative_int(value: object, name: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze_value(item) for key, item in value.items()})
    if isinstance(value, tuple):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, set):
        return frozenset(_freeze_value(item) for item in value)
    return value


def _freeze_mapping(value: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be a mapping")
    return MappingProxyType({str(key): _freeze_value(item) for key, item in value.items()})


def _canonical(value: Any) -> str:
    """A stable comparison key for deterministic reduction, never a model prompt."""
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str)


@dataclass(frozen=True, slots=True)
class TaskBrief:
    """The bounded subproblem delegated by the main orchestrator."""

    task_id: str
    parent_run_id: str
    project_id: str
    objective: str
    instructions: Tuple[str, ...] = ()
    expected_outputs: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.task_id, "task_brief.task_id")
        _require_text(self.parent_run_id, "task_brief.parent_run_id")
        _require_text(self.project_id, "task_brief.project_id")
        _require_text(self.objective, "task_brief.objective")
        if not isinstance(self.instructions, tuple) or not all(
            isinstance(item, str) and item.strip() for item in self.instructions
        ):
            raise ValueError("task_brief.instructions must be a tuple of non-empty text")
        if not isinstance(self.expected_outputs, tuple) or not all(
            isinstance(item, str) and item.strip() for item in self.expected_outputs
        ):
            raise ValueError("task_brief.expected_outputs must be a tuple of non-empty text")


@dataclass(frozen=True, slots=True)
class StateProjection:
    """Task-relevant structured state only; it intentionally has no chat history."""

    run_id: str
    revision: int
    phase: str
    objective: str
    plan: Tuple[Mapping[str, Any], ...] = ()
    facts: Mapping[str, Any] = field(default_factory=dict)
    claims: Tuple[Mapping[str, Any], ...] = ()
    schema: Mapping[str, Any] = field(default_factory=dict)
    artifact_refs: Tuple[ArtifactRef, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.run_id, "state_projection.run_id")
        _require_non_negative_int(self.revision, "state_projection.revision")
        _require_text(self.phase, "state_projection.phase")
        _require_text(self.objective, "state_projection.objective")
        if not isinstance(self.plan, tuple) or not all(isinstance(item, Mapping) for item in self.plan):
            raise ValueError("state_projection.plan must be a tuple of mappings")
        if not isinstance(self.claims, tuple) or not all(isinstance(item, Mapping) for item in self.claims):
            raise ValueError("state_projection.claims must be a tuple of mappings")
        if not isinstance(self.artifact_refs, tuple) or not all(
            isinstance(item, ArtifactRef) for item in self.artifact_refs
        ):
            raise ValueError("state_projection.artifact_refs must be a tuple of ArtifactRef")
        object.__setattr__(self, "plan", tuple(_freeze_mapping(item, "state_projection.plan item") for item in self.plan))
        object.__setattr__(self, "facts", _freeze_mapping(self.facts, "state_projection.facts"))
        object.__setattr__(self, "claims", tuple(_freeze_mapping(item, "state_projection.claim item") for item in self.claims))
        object.__setattr__(self, "schema", _freeze_mapping(self.schema, "state_projection.schema"))


@dataclass(frozen=True, slots=True)
class WorkerBudget:
    """Per-worker ceilings; a worker cannot borrow from the parent Run budget."""

    max_turns: int
    max_tokens: int
    max_seconds: float
    max_tool_calls: int

    def __post_init__(self) -> None:
        _require_non_negative_int(self.max_turns, "worker_budget.max_turns")
        _require_non_negative_int(self.max_tokens, "worker_budget.max_tokens")
        _require_non_negative_int(self.max_tool_calls, "worker_budget.max_tool_calls")
        if (
            not isinstance(self.max_seconds, (int, float))
            or isinstance(self.max_seconds, bool)
            or not math.isfinite(float(self.max_seconds))
            or self.max_seconds <= 0
        ):
            raise ValueError("worker_budget.max_seconds must be positive")


@dataclass(frozen=True, slots=True)
class WorkerUsage:
    turns: int = 0
    tokens: int = 0
    elapsed_seconds: float = 0.0
    tool_calls: int = 0

    def __post_init__(self) -> None:
        _require_non_negative_int(self.turns, "worker_usage.turns")
        _require_non_negative_int(self.tokens, "worker_usage.tokens")
        _require_non_negative_int(self.tool_calls, "worker_usage.tool_calls")
        if (
            not isinstance(self.elapsed_seconds, (int, float))
            or isinstance(self.elapsed_seconds, bool)
            or not math.isfinite(float(self.elapsed_seconds))
            or self.elapsed_seconds < 0
        ):
            raise ValueError("worker_usage.elapsed_seconds must be non-negative")


@dataclass(frozen=True, slots=True)
class ToolManifest:
    """The exact tools and reduced grant visible to one worker."""

    project_id: str
    grant: CapabilityGrant
    tools: Tuple[ToolSpec, ...]

    def __post_init__(self) -> None:
        _require_text(self.project_id, "tool_manifest.project_id")
        if not isinstance(self.grant, CapabilityGrant) or self.grant.project_id != self.project_id:
            raise ValueError("tool_manifest.grant must belong to the manifest project")
        if not isinstance(self.tools, tuple) or not all(isinstance(spec, ToolSpec) for spec in self.tools):
            raise ValueError("tool_manifest.tools must be a tuple of ToolSpec")
        names = tuple(spec.name for spec in self.tools)
        if len(names) != len(set(names)):
            raise ValueError("tool_manifest tool names must be unique")
        expected_capabilities = frozenset(spec.capability for spec in self.tools)
        if self.grant.capabilities != expected_capabilities:
            raise ValueError("tool_manifest grant capabilities must exactly match listed tools")
        if self.grant.allowed_tools != frozenset(names):
            raise ValueError("tool_manifest grant allowed_tools must exactly match listed tools")

    @classmethod
    def derive(
        cls,
        *,
        parent_grant: CapabilityGrant,
        tools: Sequence[ToolSpec],
    ) -> "ToolManifest":
        """Create the narrowest child grant possible from a parent grant."""
        selected = tuple(tools)
        if any(not parent_grant.permits(spec) for spec in selected):
            raise PermissionError("worker tool manifest exceeds parent capability grant")
        return cls(
            project_id=parent_grant.project_id,
            grant=CapabilityGrant(
                project_id=parent_grant.project_id,
                capabilities=frozenset(spec.capability for spec in selected),
                allowed_tools=frozenset(spec.name for spec in selected),
            ),
            tools=selected,
        )

    def is_subset_of(self, parent_grant: CapabilityGrant) -> bool:
        if self.project_id != parent_grant.project_id:
            return False
        if not self.grant.capabilities.issubset(parent_grant.capabilities):
            return False
        if parent_grant.allowed_tools and not self.grant.allowed_tools.issubset(parent_grant.allowed_tools):
            return False
        return all(parent_grant.permits(spec) for spec in self.tools)

    def spec(self, name: str) -> Optional[ToolSpec]:
        for spec in self.tools:
            if spec.name == name:
                return spec
        return None


@dataclass(frozen=True, slots=True)
class WorkerObservation:
    """A worker's candidate finding; it is not a mutation of global State."""

    kind: str
    subject: str
    summary: str
    data: Mapping[str, Any] = field(default_factory=dict)
    artifact_refs: Tuple[ArtifactRef, ...] = ()
    dedupe_key: str = ""
    conflict_key: str = ""

    def __post_init__(self) -> None:
        _require_text(self.kind, "worker_observation.kind")
        _require_text(self.subject, "worker_observation.subject")
        _require_text(self.summary, "worker_observation.summary")
        if self.dedupe_key:
            _require_text(self.dedupe_key, "worker_observation.dedupe_key")
        if self.conflict_key:
            _require_text(self.conflict_key, "worker_observation.conflict_key")
        if not isinstance(self.artifact_refs, tuple) or not all(
            isinstance(item, ArtifactRef) for item in self.artifact_refs
        ):
            raise ValueError("worker_observation.artifact_refs must be a tuple of ArtifactRef")
        object.__setattr__(self, "data", _freeze_mapping(self.data, "worker_observation.data"))

    @property
    def canonical_value(self) -> str:
        return _canonical({"kind": self.kind, "subject": self.subject, "summary": self.summary, "data": self.data})

    @property
    def resolved_dedupe_key(self) -> str:
        return self.dedupe_key or hashlib.sha256(self.canonical_value.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class WorkerResult:
    worker_id: str
    role: WorkerRole
    status: WorkerResultStatus
    observations: Tuple[WorkerObservation, ...] = ()
    usage: WorkerUsage = field(default_factory=WorkerUsage)
    failure_code: Optional[str] = None
    diagnostics: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.worker_id, "worker_result.worker_id")
        if not isinstance(self.role, WorkerRole):
            raise ValueError("worker_result.role must be a WorkerRole")
        if not isinstance(self.status, WorkerResultStatus):
            raise ValueError("worker_result.status must be a WorkerResultStatus")
        if not isinstance(self.observations, tuple) or not all(
            isinstance(item, WorkerObservation) for item in self.observations
        ):
            raise ValueError("worker_result.observations must be a tuple of WorkerObservation")
        if not isinstance(self.usage, WorkerUsage):
            raise ValueError("worker_result.usage must be a WorkerUsage")
        if self.failure_code is not None:
            _require_text(self.failure_code, "worker_result.failure_code")
        object.__setattr__(self, "diagnostics", _freeze_mapping(self.diagnostics, "worker_result.diagnostics"))

    @classmethod
    def failure(
        cls,
        *,
        worker_id: str,
        role: WorkerRole,
        status: WorkerResultStatus,
        code: str,
        diagnostics: Optional[Mapping[str, Any]] = None,
        usage: Optional[WorkerUsage] = None,
    ) -> "WorkerResult":
        return cls(
            worker_id=worker_id,
            role=role,
            status=status,
            failure_code=code,
            diagnostics=diagnostics or {},
            usage=usage or WorkerUsage(),
        )


@runtime_checkable
class SpecialistWorker(Protocol):
    """A model-independent worker boundary; implementations cannot receive global State."""

    role: WorkerRole

    def execute(
        self,
        *,
        worker_id: str,
        brief: TaskBrief,
        state: StateProjection,
        manifest: ToolManifest,
        budget: WorkerBudget,
        tools: "WorkerToolClient",
        workspace: Path,
        cancellation_token: threading.Event,
        deadline: float,
    ) -> WorkerResult:
        ...


@runtime_checkable
class SequentialFallback(Protocol):
    """A main-graph policy used when a specialist role remains disabled."""

    def execute(
        self,
        *,
        worker_id: str,
        role: WorkerRole,
        brief: TaskBrief,
        state: StateProjection,
        manifest: ToolManifest,
        budget: WorkerBudget,
        tools: "WorkerToolClient",
        workspace: Path,
        cancellation_token: threading.Event,
        deadline: float,
    ) -> WorkerResult:
        ...


WorkerHandler = Callable[
    [str, TaskBrief, StateProjection, ToolManifest, WorkerBudget, "WorkerToolClient", Path, threading.Event, float],
    WorkerResult,
]


class _InjectedWorker:
    """Adapter base for composition-time injected logic, never a real model client."""

    role: WorkerRole

    def __init__(self, handler: WorkerHandler) -> None:
        if not callable(handler):
            raise TypeError("worker handler must be callable")
        self._handler = handler

    def execute(
        self,
        *,
        worker_id: str,
        brief: TaskBrief,
        state: StateProjection,
        manifest: ToolManifest,
        budget: WorkerBudget,
        tools: "WorkerToolClient",
        workspace: Path,
        cancellation_token: threading.Event,
        deadline: float,
    ) -> WorkerResult:
        return self._handler(worker_id, brief, state, manifest, budget, tools, workspace, cancellation_token, deadline)


class SchemaScout(_InjectedWorker):
    role = WorkerRole.SCHEMA_SCOUT


class ClaimVerifier(_InjectedWorker):
    role = WorkerRole.CLAIM_VERIFIER


class WarehouseArchitect(_InjectedWorker):
    role = WorkerRole.WAREHOUSE_ARCHITECT


class BuildVerifier(_InjectedWorker):
    role = WorkerRole.BUILD_VERIFIER


@dataclass(frozen=True, slots=True)
class WorkerActivationEvidence:
    """Golden Eval comparison required before a role can receive traffic."""

    role: WorkerRole
    suite_id: str
    sample_count: int
    baseline_quality: float
    candidate_quality: float
    baseline_coverage: float
    candidate_coverage: float
    baseline_latency_ms: float
    candidate_latency_ms: float
    candidate_cost: float
    cost_cap: float

    def __post_init__(self) -> None:
        if not isinstance(self.role, WorkerRole):
            raise ValueError("activation_evidence.role must be a WorkerRole")
        _require_text(self.suite_id, "activation_evidence.suite_id")
        if type(self.sample_count) is not int or self.sample_count <= 0:
            raise ValueError("activation_evidence.sample_count must be positive")
        for name in (
            "baseline_quality",
            "candidate_quality",
            "baseline_coverage",
            "candidate_coverage",
            "baseline_latency_ms",
            "candidate_latency_ms",
            "candidate_cost",
            "cost_cap",
        ):
            value = getattr(self, name)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
                or value < 0
            ):
                raise ValueError(f"activation_evidence.{name} must be non-negative")


@dataclass(frozen=True, slots=True)
class ActivationDecision:
    role: WorkerRole
    enabled: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ActivationPolicy:
    """Default-deny role activation backed by measurable Golden Eval evidence."""

    enabled_roles: FrozenSet[WorkerRole] = frozenset()
    min_sample_count: int = 1
    min_quality_gain: float = 0.0
    min_coverage_gain: float = 0.0
    min_latency_gain_ms: float = 0.0
    max_candidate_cost: Optional[float] = None

    def __post_init__(self) -> None:
        try:
            roles = frozenset(WorkerRole(role) for role in self.enabled_roles)
        except (TypeError, ValueError) as exc:
            raise ValueError("activation_policy.enabled_roles must contain WorkerRole values") from exc
        object.__setattr__(self, "enabled_roles", roles)
        if type(self.min_sample_count) is not int or self.min_sample_count <= 0:
            raise ValueError("activation_policy.min_sample_count must be positive")
        for name in ("min_quality_gain", "min_coverage_gain", "min_latency_gain_ms"):
            value = getattr(self, name)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
                or value < 0
            ):
                raise ValueError(f"activation_policy.{name} must be non-negative")
        if self.max_candidate_cost is not None and (
            not isinstance(self.max_candidate_cost, (int, float))
            or isinstance(self.max_candidate_cost, bool)
            or not math.isfinite(float(self.max_candidate_cost))
            or self.max_candidate_cost < 0
        ):
            raise ValueError("activation_policy.max_candidate_cost must be non-negative")

    def decide(self, role: WorkerRole, evidence: Optional[WorkerActivationEvidence]) -> ActivationDecision:
        if role not in self.enabled_roles:
            return ActivationDecision(role, False, "role_disabled_by_policy")
        if evidence is None:
            return ActivationDecision(role, False, "golden_eval_evidence_required")
        if evidence.role is not role:
            return ActivationDecision(role, False, "golden_eval_role_mismatch")
        if evidence.sample_count < self.min_sample_count:
            return ActivationDecision(role, False, "golden_eval_sample_count_insufficient")
        cost_cap = evidence.cost_cap
        if self.max_candidate_cost is not None:
            cost_cap = min(cost_cap, self.max_candidate_cost)
        if evidence.candidate_cost > cost_cap:
            return ActivationDecision(role, False, "golden_eval_cost_cap_exceeded")
        quality_improved = (
            evidence.candidate_quality > evidence.baseline_quality
            and evidence.candidate_quality - evidence.baseline_quality >= self.min_quality_gain
        )
        coverage_improved = (
            evidence.candidate_coverage > evidence.baseline_coverage
            and evidence.candidate_coverage - evidence.baseline_coverage >= self.min_coverage_gain
        )
        latency_improved = (
            evidence.candidate_latency_ms < evidence.baseline_latency_ms
            and evidence.baseline_latency_ms - evidence.candidate_latency_ms >= self.min_latency_gain_ms
        )
        if not (quality_improved or coverage_improved or latency_improved):
            return ActivationDecision(role, False, "golden_eval_improvement_not_proven")
        return ActivationDecision(role, True, "golden_eval_gate_passed")


class WorkerToolClient:
    """A per-worker gateway facade enforcing manifest, deadline, and call budget."""

    def __init__(
        self,
        *,
        gateway: ToolGateway,
        manifest: ToolManifest,
        run_id: str,
        worker_id: str,
        budget: WorkerBudget,
        deadline: float,
        cancellation_token: threading.Event,
    ) -> None:
        self._gateway = gateway
        self._manifest = manifest
        self._run_id = run_id
        self._worker_id = worker_id
        self._budget = budget
        self._deadline = deadline
        self._cancellation_token = cancellation_token
        self._lock = threading.Lock()
        self._tool_calls = 0

    @property
    def manifest(self) -> ToolManifest:
        return self._manifest

    @property
    def tool_calls_used(self) -> int:
        with self._lock:
            return self._tool_calls

    def execute(
        self,
        *,
        tool_name: str,
        args: Mapping[str, Any],
        action_id: str,
        idempotency_key: str,
    ) -> ToolObservation:
        _require_text(tool_name, "worker_tool.tool_name")
        _require_text(action_id, "worker_tool.action_id")
        _require_text(idempotency_key, "worker_tool.idempotency_key")
        if not isinstance(args, Mapping):
            raise ValueError("worker_tool.args must be a mapping")
        if self._cancellation_token.is_set():
            return ToolObservation.cancelled(data={"stage": "worker_cancelled"})
        if time.monotonic() >= self._deadline:
            self._cancellation_token.set()
            return ToolObservation.cancelled(data={"stage": "worker_deadline"})
        if self._manifest.spec(tool_name) is None:
            return ToolObservation.blocked("worker_tool_not_in_manifest", data={"tool_name": tool_name})
        with self._lock:
            if self._tool_calls >= self._budget.max_tool_calls:
                return ToolObservation.blocked("worker_tool_budget_exhausted")
            self._tool_calls += 1
        return self._gateway.execute(
            ToolRequest(
                project_id=self._manifest.project_id,
                run_id=self._run_id,
                action_id=f"{self._worker_id}:{action_id}",
                tool_name=tool_name,
                args=args,
                idempotency_key=f"{self._worker_id}:{idempotency_key}",
            ),
            grant=self._manifest.grant,
            cancellation_token=self._cancellation_token,
        )


@dataclass(frozen=True, slots=True)
class WorkerAssignment:
    worker_id: str
    role: WorkerRole
    brief: TaskBrief
    state: StateProjection
    manifest: ToolManifest
    budget: WorkerBudget
    activation_evidence: Optional[WorkerActivationEvidence] = None
    serial_fallback: Optional[SequentialFallback] = None

    def __post_init__(self) -> None:
        _require_text(self.worker_id, "worker_assignment.worker_id")
        if not isinstance(self.role, WorkerRole):
            raise ValueError("worker_assignment.role must be a WorkerRole")
        if not isinstance(self.brief, TaskBrief) or not isinstance(self.state, StateProjection):
            raise ValueError("worker_assignment requires TaskBrief and StateProjection")
        if not isinstance(self.manifest, ToolManifest) or not isinstance(self.budget, WorkerBudget):
            raise ValueError("worker_assignment requires ToolManifest and WorkerBudget")
        if self.brief.parent_run_id != self.state.run_id:
            raise ValueError("worker_assignment brief parent run must match state projection")
        if self.brief.project_id != self.manifest.project_id:
            raise ValueError("worker_assignment brief project must match tool manifest")
        if self.activation_evidence is not None and not isinstance(
            self.activation_evidence, WorkerActivationEvidence
        ):
            raise ValueError("worker_assignment.activation_evidence must be WorkerActivationEvidence")
        if self.serial_fallback is not None and not isinstance(self.serial_fallback, SequentialFallback):
            raise TypeError("worker_assignment.serial_fallback must implement SequentialFallback")


@dataclass(frozen=True, slots=True)
class WorkerConflict:
    conflict_key: str
    observations: Tuple[WorkerObservation, ...]

    def __post_init__(self) -> None:
        _require_text(self.conflict_key, "worker_conflict.conflict_key")
        if len(self.observations) < 2 or not all(isinstance(item, WorkerObservation) for item in self.observations):
            raise ValueError("worker_conflict requires at least two WorkerObservation values")


@dataclass(frozen=True, slots=True)
class WorkerBatchResult:
    """Structured worker output for the orchestrator to reduce into global State."""

    results: Tuple[WorkerResult, ...]
    observations: Tuple[WorkerObservation, ...]
    conflicts: Tuple[WorkerConflict, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.results, tuple) or not all(isinstance(item, WorkerResult) for item in self.results):
            raise ValueError("worker_batch.results must be a tuple of WorkerResult")
        if not isinstance(self.observations, tuple) or not all(
            isinstance(item, WorkerObservation) for item in self.observations
        ):
            raise ValueError("worker_batch.observations must be a tuple of WorkerObservation")
        if not isinstance(self.conflicts, tuple) or not all(isinstance(item, WorkerConflict) for item in self.conflicts):
            raise ValueError("worker_batch.conflicts must be a tuple of WorkerConflict")


class SpecialistWorkerPool:
    """Composition-time role registry; it does not own Run state or a model client."""

    def __init__(self, workers: Sequence[SpecialistWorker] = ()) -> None:
        self._workers: dict[WorkerRole, SpecialistWorker] = {}
        for worker in workers:
            self.register(worker)

    def register(self, worker: SpecialistWorker) -> None:
        if not isinstance(worker, SpecialistWorker):
            raise TypeError("worker must implement SpecialistWorker")
        if worker.role in self._workers:
            raise ValueError(f"worker role already registered: {worker.role.value}")
        self._workers[worker.role] = worker

    def get(self, role: WorkerRole) -> Optional[SpecialistWorker]:
        return self._workers.get(role)

    def roles(self) -> Tuple[WorkerRole, ...]:
        return tuple(sorted(self._workers, key=lambda role: role.value))


class WorkerCoordinator:
    """Run-scoped dispatch only; the caller remains the sole global State owner."""

    def __init__(
        self,
        *,
        pool: SpecialistWorkerPool,
        gateway: ToolGateway,
        activation_policy: Optional[ActivationPolicy] = None,
        max_parallel_workers: int = 4,
    ) -> None:
        if not isinstance(pool, SpecialistWorkerPool):
            raise TypeError("pool must be a SpecialistWorkerPool")
        if not isinstance(gateway, ToolGateway):
            raise TypeError("gateway must be a ToolGateway")
        if type(max_parallel_workers) is not int or max_parallel_workers <= 0:
            raise ValueError("max_parallel_workers must be positive")
        self._pool = pool
        self._gateway = gateway
        self._activation_policy = activation_policy or ActivationPolicy()
        self._max_parallel_workers = max_parallel_workers

    def coordinate(
        self,
        assignments: Sequence[WorkerAssignment],
        *,
        parent_grant: CapabilityGrant,
        run_root: str | Path,
        cancellation_token: Optional[threading.Event] = None,
        deadline: Optional[float] = None,
    ) -> WorkerBatchResult:
        """Dispatch eligible workers, then return a deterministic, non-mutating merge."""
        if not isinstance(parent_grant, CapabilityGrant):
            raise TypeError("parent_grant must be a CapabilityGrant")
        if not isinstance(assignments, Sequence) or any(not isinstance(item, WorkerAssignment) for item in assignments):
            raise TypeError("assignments must contain WorkerAssignment values")
        ordered = tuple(sorted(assignments, key=lambda item: (item.role.value, item.worker_id)))
        if len({item.worker_id for item in ordered}) != len(ordered):
            raise ValueError("worker assignment ids must be unique")
        for assignment in ordered:
            if not assignment.manifest.is_subset_of(parent_grant):
                raise PermissionError("worker tool manifest exceeds parent grant")
            if assignment.brief.project_id != parent_grant.project_id:
                raise PermissionError("worker assignment project differs from parent grant")
        root = self._resolve_run_root(run_root)
        child_cancel = threading.Event()
        parent_cancel = cancellation_token
        absolute_deadline = deadline if deadline is not None else float("inf")
        if (
            not isinstance(absolute_deadline, (int, float))
            or isinstance(absolute_deadline, bool)
            or math.isnan(float(absolute_deadline))
        ):
            raise ValueError("deadline must be a monotonic timestamp")

        parallel: list[WorkerAssignment] = []
        fallbacks: list[WorkerAssignment] = []
        immediate: dict[str, WorkerResult] = {}
        for assignment in ordered:
            decision = self._activation_policy.decide(assignment.role, assignment.activation_evidence)
            if decision.enabled and self._pool.get(assignment.role) is not None:
                parallel.append(assignment)
            elif assignment.serial_fallback is not None:
                fallbacks.append(assignment)
            else:
                code = decision.reason if not decision.enabled else "worker_role_not_registered"
                immediate[assignment.worker_id] = WorkerResult.failure(
                    worker_id=assignment.worker_id,
                    role=assignment.role,
                    status=WorkerResultStatus.DISABLED,
                    code=code,
                )

        results = dict(immediate)
        results.update(self._run_parallel(parallel, root, child_cancel, parent_cancel, absolute_deadline))
        # Disabled specialist paths intentionally fall back one at a time, so a
        # normal graph policy remains usable without multi-worker fan-out.
        for assignment in fallbacks:
            if self._is_cancelled(child_cancel, parent_cancel):
                results[assignment.worker_id] = self._stopped_result(assignment, WorkerResultStatus.CANCELLED, "parent_cancelled")
                continue
            if time.monotonic() >= absolute_deadline:
                child_cancel.set()
                results[assignment.worker_id] = self._stopped_result(assignment, WorkerResultStatus.TIMED_OUT, "coordinator_deadline")
                continue
            assert assignment.serial_fallback is not None
            results[assignment.worker_id] = self._invoke(
                assignment,
                assignment.serial_fallback,
                root,
                child_cancel,
                parent_cancel,
                absolute_deadline,
                is_fallback=True,
            )
        return self._merge(tuple(results[assignment.worker_id] for assignment in ordered))

    def _run_parallel(
        self,
        assignments: Sequence[WorkerAssignment],
        root: Path,
        child_cancel: threading.Event,
        parent_cancel: Optional[threading.Event],
        deadline: float,
    ) -> Mapping[str, WorkerResult]:
        if not assignments:
            return {}
        executor = ThreadPoolExecutor(
            max_workers=min(self._max_parallel_workers, len(assignments)),
            thread_name_prefix="opsmind-worker",
        )
        futures: dict[Future[WorkerResult], WorkerAssignment] = {}
        results: dict[str, WorkerResult] = {}
        try:
            for assignment in assignments:
                worker = self._pool.get(assignment.role)
                assert worker is not None
                futures[
                    executor.submit(
                        self._invoke,
                        assignment,
                        worker,
                        root,
                        child_cancel,
                        parent_cancel,
                        deadline,
                        is_fallback=False,
                    )
                ] = assignment
            pending = set(futures)
            while pending:
                if self._is_cancelled(child_cancel, parent_cancel):
                    child_cancel.set()
                    status, code = WorkerResultStatus.CANCELLED, "parent_cancelled"
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    child_cancel.set()
                    status, code = WorkerResultStatus.TIMED_OUT, "coordinator_deadline"
                    break
                done, pending = wait(pending, timeout=min(0.05, remaining), return_when=FIRST_COMPLETED)
                for future in done:
                    assignment = futures[future]
                    try:
                        results[assignment.worker_id] = future.result()
                    except BaseException as exc:
                        results[assignment.worker_id] = self._exception_result(assignment, exc)
            else:
                return results
            for future in pending:
                assignment = futures[future]
                future.cancel()
                results[assignment.worker_id] = self._stopped_result(assignment, status, code)
            return results
        finally:
            # A non-cooperative worker cannot be killed by Python.  It only has
            # its isolated workspace and a cancelled gateway client after this.
            executor.shutdown(wait=False, cancel_futures=True)

    def _invoke(
        self,
        assignment: WorkerAssignment,
        implementation: SpecialistWorker | SequentialFallback,
        root: Path,
        child_cancel: threading.Event,
        parent_cancel: Optional[threading.Event],
        coordinator_deadline: float,
        *,
        is_fallback: bool,
    ) -> WorkerResult:
        started = time.monotonic()
        deadline = min(coordinator_deadline, started + float(assignment.budget.max_seconds))
        if self._is_cancelled(child_cancel, parent_cancel):
            return self._stopped_result(assignment, WorkerResultStatus.CANCELLED, "parent_cancelled")
        if started >= deadline:
            return self._stopped_result(assignment, WorkerResultStatus.TIMED_OUT, "worker_deadline")
        workspace = self._workspace_for(root, assignment.worker_id)
        workspace.mkdir(parents=True, exist_ok=False)
        tools = WorkerToolClient(
            gateway=self._gateway,
            manifest=assignment.manifest,
            run_id=assignment.state.run_id,
            worker_id=assignment.worker_id,
            budget=assignment.budget,
            deadline=deadline,
            cancellation_token=child_cancel,
        )
        try:
            result = implementation.execute(
                worker_id=assignment.worker_id,
                role=assignment.role,
                brief=assignment.brief,
                state=assignment.state,
                manifest=assignment.manifest,
                budget=assignment.budget,
                tools=tools,
                workspace=workspace,
                cancellation_token=child_cancel,
                deadline=deadline,
            ) if is_fallback else implementation.execute(
                worker_id=assignment.worker_id,
                brief=assignment.brief,
                state=assignment.state,
                manifest=assignment.manifest,
                budget=assignment.budget,
                tools=tools,
                workspace=workspace,
                cancellation_token=child_cancel,
                deadline=deadline,
            )
        except BaseException as exc:
            return self._exception_result(assignment, exc, elapsed=time.monotonic() - started, tool_calls=tools.tool_calls_used)
        elapsed = time.monotonic() - started
        return self._normalize_result(assignment, result, elapsed, tools.tool_calls_used, deadline, child_cancel, parent_cancel)

    @staticmethod
    def _resolve_run_root(run_root: str | Path) -> Path:
        root = Path(run_root).resolve()
        if not root.is_dir():
            raise ValueError("run_root must be an existing directory")
        return root

    @staticmethod
    def _workspace_for(root: Path, worker_id: str) -> Path:
        # Hashing avoids accepting path syntax from externally supplied IDs.
        component = hashlib.sha256(worker_id.encode("utf-8")).hexdigest()[:20]
        invocation = uuid.uuid4().hex[:12]
        workspace = (root / "workers" / component / invocation).resolve()
        try:
            workspace.relative_to(root)
        except ValueError as exc:
            raise PermissionError("worker workspace escapes run root") from exc
        return workspace

    @staticmethod
    def _is_cancelled(child_cancel: threading.Event, parent_cancel: Optional[threading.Event]) -> bool:
        return child_cancel.is_set() or (parent_cancel is not None and parent_cancel.is_set())

    @staticmethod
    def _stopped_result(assignment: WorkerAssignment, status: WorkerResultStatus, code: str) -> WorkerResult:
        return WorkerResult.failure(worker_id=assignment.worker_id, role=assignment.role, status=status, code=code)

    @staticmethod
    def _exception_result(
        assignment: WorkerAssignment,
        exc: BaseException,
        *,
        elapsed: float = 0.0,
        tool_calls: int = 0,
    ) -> WorkerResult:
        return WorkerResult.failure(
            worker_id=assignment.worker_id,
            role=assignment.role,
            status=WorkerResultStatus.FAILED,
            code="worker_exception",
            diagnostics={"error_type": type(exc).__name__},
            usage=WorkerUsage(elapsed_seconds=max(0.0, elapsed), tool_calls=tool_calls),
        )

    @staticmethod
    def _normalize_result(
        assignment: WorkerAssignment,
        result: object,
        elapsed: float,
        tool_calls: int,
        deadline: float,
        child_cancel: threading.Event,
        parent_cancel: Optional[threading.Event],
    ) -> WorkerResult:
        if not isinstance(result, WorkerResult):
            return WorkerCoordinator._exception_result(assignment, TypeError("invalid WorkerResult"), elapsed=elapsed, tool_calls=tool_calls)
        if result.worker_id != assignment.worker_id or result.role is not assignment.role:
            return WorkerResult.failure(
                worker_id=assignment.worker_id,
                role=assignment.role,
                status=WorkerResultStatus.FAILED,
                code="worker_identity_mismatch",
                usage=WorkerUsage(elapsed_seconds=elapsed, tool_calls=tool_calls),
            )
        usage = replace(
            result.usage,
            elapsed_seconds=max(result.usage.elapsed_seconds, elapsed),
            tool_calls=max(result.usage.tool_calls, tool_calls),
        )
        if (
            usage.turns > assignment.budget.max_turns
            or usage.tokens > assignment.budget.max_tokens
            or usage.tool_calls > assignment.budget.max_tool_calls
            or usage.elapsed_seconds > assignment.budget.max_seconds
        ):
            return WorkerResult.failure(
                worker_id=assignment.worker_id,
                role=assignment.role,
                status=WorkerResultStatus.BUDGET_EXHAUSTED,
                code="worker_budget_exhausted",
                usage=usage,
            )
        if WorkerCoordinator._is_cancelled(child_cancel, parent_cancel):
            return WorkerCoordinator._stopped_result(assignment, WorkerResultStatus.CANCELLED, "parent_cancelled")
        if time.monotonic() >= deadline:
            return WorkerCoordinator._stopped_result(assignment, WorkerResultStatus.TIMED_OUT, "worker_deadline")
        return replace(result, usage=usage)

    @staticmethod
    def _merge(results: Tuple[WorkerResult, ...]) -> WorkerBatchResult:
        ordered_results = tuple(sorted(results, key=lambda item: (item.role.value, item.worker_id)))
        candidates = [
            observation
            for result in ordered_results
            if result.status is WorkerResultStatus.SUCCEEDED
            for observation in result.observations
        ]
        by_dedupe: dict[str, list[WorkerObservation]] = defaultdict(list)
        for observation in candidates:
            by_dedupe[observation.resolved_dedupe_key].append(observation)
        observations = tuple(
            min(group, key=lambda item: item.canonical_value)
            for _, group in sorted(by_dedupe.items())
        )
        by_conflict: dict[str, list[WorkerObservation]] = defaultdict(list)
        for observation in observations:
            if observation.conflict_key:
                by_conflict[observation.conflict_key].append(observation)
        conflicts = tuple(
            WorkerConflict(
                conflict_key=key,
                observations=tuple(sorted(group, key=lambda item: item.canonical_value)),
            )
            for key, group in sorted(by_conflict.items())
            if len({item.canonical_value for item in group}) > 1
        )
        return WorkerBatchResult(results=ordered_results, observations=observations, conflicts=conflicts)


__all__ = [
    "ActivationDecision",
    "ActivationPolicy",
    "BuildVerifier",
    "ClaimVerifier",
    "SchemaScout",
    "SequentialFallback",
    "SpecialistWorker",
    "SpecialistWorkerPool",
    "StateProjection",
    "TaskBrief",
    "ToolManifest",
    "WarehouseArchitect",
    "WorkerActivationEvidence",
    "WorkerAssignment",
    "WorkerBatchResult",
    "WorkerBudget",
    "WorkerConflict",
    "WorkerCoordinator",
    "WorkerObservation",
    "WorkerResult",
    "WorkerResultStatus",
    "WorkerRole",
    "WorkerToolClient",
    "WorkerUsage",
]
