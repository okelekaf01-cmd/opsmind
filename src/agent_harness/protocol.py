"""Immutable values shared by Agent Harness graph nodes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType


class TaskKind(str, Enum):
    ASK = "ask"
    INVESTIGATION = "investigation"
    WAREHOUSE_BUILD = "warehouse_build"


class RunPhase(str, Enum):
    ORIENT = "orient"
    CLARIFY = "clarify"
    PLAN = "plan"
    EXPLORE = "explore"
    EXECUTE = "execute"
    REPAIR = "repair"
    VERIFY = "verify"
    SYNTHESIZE = "synthesize"
    LEARN = "learn"
    WAITING_INPUT = "waiting_input"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StopReason(str, Enum):
    COMPLETED = "completed"
    NEEDS_INPUT = "needs_input"
    BUDGET_EXHAUSTED = "budget_exhausted"
    POLICY_BLOCKED = "policy_blocked"
    CANCELLED = "cancelled"
    FAILED = "failed"


class HarnessProtocolError(ValueError):
    """A public Harness value violates its declared protocol."""


class InvalidStateError(HarnessProtocolError):
    """A state is internally inconsistent."""


class IllegalTransitionError(HarnessProtocolError):
    """A node requested a transition outside the state graph."""


class InteractionRequiredError(HarnessProtocolError):
    """A paused run requires explicit user input before it can advance."""


class TerminalStateError(HarnessProtocolError):
    """A terminal run was asked to advance again."""


class BudgetExceededError(HarnessProtocolError):
    """A budget counter would exceed its configured limit."""


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise HarnessProtocolError(f"{field_name} must be a non-empty string")


def _require_instance(value: object, expected_type: type, field_name: str) -> None:
    if not isinstance(value, expected_type):
        raise HarnessProtocolError(f"{field_name} must be {expected_type.__name__}")


def _require_non_negative_int(value: object, field_name: str) -> int:
    if type(value) is not int or value < 0:
        raise HarnessProtocolError(f"{field_name} must be a non-negative integer")
    return value


def _require_tuple(value: object, item_type: type, field_name: str) -> tuple[object, ...]:
    if type(value) is not tuple:
        raise HarnessProtocolError(f"{field_name} must be a tuple")
    if any(not isinstance(item, item_type) for item in value):
        raise HarnessProtocolError(f"{field_name} must contain only {item_type.__name__}")
    return value


def _require_unique_attribute(
    values: tuple[object, ...],
    attribute: str,
    field_name: str,
) -> None:
    identifiers = tuple(getattr(value, attribute) for value in values)
    if len(identifiers) != len(set(identifiers)):
        raise InvalidStateError(f"{field_name} identifiers must be unique")


@dataclass(frozen=True, slots=True)
class Objective:
    text: str

    def __post_init__(self) -> None:
        _require_text(self.text, "objective.text")


@dataclass(frozen=True, slots=True)
class InteractionInput:
    input_id: str
    content: str

    def __post_init__(self) -> None:
        _require_text(self.input_id, "interaction_input.input_id")
        _require_text(self.content, "interaction_input.content")


@dataclass(frozen=True, slots=True)
class PlanStep:
    step_id: str
    description: str

    def __post_init__(self) -> None:
        _require_text(self.step_id, "plan_step.step_id")
        _require_text(self.description, "plan_step.description")


@dataclass(frozen=True, slots=True)
class Hypothesis:
    hypothesis_id: str
    statement: str

    def __post_init__(self) -> None:
        _require_text(self.hypothesis_id, "hypothesis.hypothesis_id")
        _require_text(self.statement, "hypothesis.statement")


@dataclass(frozen=True, slots=True)
class Action:
    action_id: str
    kind: str
    purpose: str

    def __post_init__(self) -> None:
        _require_text(self.action_id, "action.action_id")
        _require_text(self.kind, "action.kind")
        _require_text(self.purpose, "action.purpose")


@dataclass(frozen=True, slots=True)
class Observation:
    observation_id: str
    action_id: str
    summary: str

    def __post_init__(self) -> None:
        _require_text(self.observation_id, "observation.observation_id")
        _require_text(self.action_id, "observation.action_id")
        _require_text(self.summary, "observation.summary")


@dataclass(frozen=True, slots=True)
class Claim:
    claim_id: str
    statement: str

    def __post_init__(self) -> None:
        _require_text(self.claim_id, "claim.claim_id")
        _require_text(self.statement, "claim.statement")


@dataclass(frozen=True, slots=True)
class ArtifactRef:
    artifact_id: str
    uri: str

    def __post_init__(self) -> None:
        _require_text(self.artifact_id, "artifact.artifact_id")
        _require_text(self.uri, "artifact.uri")


@dataclass(frozen=True, slots=True)
class RunFailure:
    code: str
    message: str

    def __post_init__(self) -> None:
        _require_text(self.code, "failure.code")
        _require_text(self.message, "failure.message")


@dataclass(frozen=True, slots=True)
class BudgetLedger:
    max_steps: int
    max_model_calls: int
    max_tool_calls: int
    steps_used: int = 0
    model_calls_used: int = 0
    tool_calls_used: int = 0

    def __post_init__(self) -> None:
        _require_non_negative_int(self.max_steps, "budget.max_steps")
        _require_non_negative_int(self.max_model_calls, "budget.max_model_calls")
        _require_non_negative_int(self.max_tool_calls, "budget.max_tool_calls")
        _require_non_negative_int(self.steps_used, "budget.steps_used")
        _require_non_negative_int(self.model_calls_used, "budget.model_calls_used")
        _require_non_negative_int(self.tool_calls_used, "budget.tool_calls_used")
        if self.steps_used > self.max_steps:
            raise HarnessProtocolError("steps_used cannot exceed max_steps")
        if self.model_calls_used > self.max_model_calls:
            raise HarnessProtocolError("model_calls_used cannot exceed max_model_calls")
        if self.tool_calls_used > self.max_tool_calls:
            raise HarnessProtocolError("tool_calls_used cannot exceed max_tool_calls")

    def consume(
        self,
        *,
        steps: int = 0,
        model_calls: int = 0,
        tool_calls: int = 0,
    ) -> BudgetLedger:
        _require_non_negative_int(steps, "budget.consume.steps")
        _require_non_negative_int(model_calls, "budget.consume.model_calls")
        _require_non_negative_int(tool_calls, "budget.consume.tool_calls")
        if (
            self.steps_used + steps > self.max_steps
            or self.model_calls_used + model_calls > self.max_model_calls
            or self.tool_calls_used + tool_calls > self.max_tool_calls
        ):
            raise BudgetExceededError("budget consumption would exceed a configured limit")
        next_budget = BudgetLedger(
            max_steps=self.max_steps,
            max_model_calls=self.max_model_calls,
            max_tool_calls=self.max_tool_calls,
            steps_used=self.steps_used + steps,
            model_calls_used=self.model_calls_used + model_calls,
            tool_calls_used=self.tool_calls_used + tool_calls,
        )
        return next_budget


@dataclass(frozen=True, slots=True)
class TransitionProposal:
    phase: RunPhase
    stop_reason: StopReason | None = None

    def __post_init__(self) -> None:
        _require_instance(self.phase, RunPhase, "transition.phase")
        if self.stop_reason is not None:
            _require_instance(self.stop_reason, StopReason, "transition.stop_reason")


@dataclass(frozen=True, slots=True)
class StatePatch:
    replace_plan: tuple[PlanStep, ...] | None = None
    append_hypotheses: tuple[Hypothesis, ...] = ()
    append_actions: tuple[Action, ...] = ()
    append_observations: tuple[Observation, ...] = ()
    append_claims: tuple[Claim, ...] = ()
    append_artifacts: tuple[ArtifactRef, ...] = ()
    append_failures: tuple[RunFailure, ...] = ()

    def __post_init__(self) -> None:
        if self.replace_plan is not None:
            _require_tuple(self.replace_plan, PlanStep, "patch.replace_plan")
        _require_tuple(self.append_hypotheses, Hypothesis, "patch.append_hypotheses")
        _require_tuple(self.append_actions, Action, "patch.append_actions")
        _require_tuple(self.append_observations, Observation, "patch.append_observations")
        _require_tuple(self.append_claims, Claim, "patch.append_claims")
        _require_tuple(self.append_artifacts, ArtifactRef, "patch.append_artifacts")
        _require_tuple(self.append_failures, RunFailure, "patch.append_failures")


@dataclass(frozen=True, slots=True)
class NodeResult:
    patch: StatePatch
    transition: TransitionProposal
    progress: str | None = None
    model_calls: int = 0
    tool_calls: int = 0

    def __post_init__(self) -> None:
        _require_instance(self.patch, StatePatch, "node_result.patch")
        _require_instance(self.transition, TransitionProposal, "node_result.transition")
        if self.progress is not None:
            _require_text(self.progress, "node_result.progress")
        _require_non_negative_int(self.model_calls, "node_result.model_calls")
        _require_non_negative_int(self.tool_calls, "node_result.tool_calls")


@dataclass(frozen=True, slots=True)
class AgentRunState:
    schema_version: int
    run_id: str
    task_kind: TaskKind
    phase: RunPhase
    objective: Objective
    revision: int
    event_sequence: int
    budget: BudgetLedger
    plan: tuple[PlanStep, ...] = ()
    hypotheses: tuple[Hypothesis, ...] = ()
    actions: tuple[Action, ...] = ()
    observations: tuple[Observation, ...] = ()
    claims: tuple[Claim, ...] = ()
    artifacts: tuple[ArtifactRef, ...] = ()
    failures: tuple[RunFailure, ...] = ()
    inputs: tuple[InteractionInput, ...] = ()
    stop_reason: StopReason | None = None

    def __post_init__(self) -> None:
        _require_text(self.run_id, "state.run_id")
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise InvalidStateError("schema_version must be 1")
        _require_instance(self.task_kind, TaskKind, "state.task_kind")
        _require_instance(self.phase, RunPhase, "state.phase")
        _require_instance(self.objective, Objective, "state.objective")
        _require_instance(self.budget, BudgetLedger, "state.budget")
        if type(self.revision) is not int or type(self.event_sequence) is not int:
            raise InvalidStateError("revision and event_sequence must be integers")
        if self.revision < 0:
            raise InvalidStateError("revision must be non-negative")
        if self.event_sequence < 2:
            raise InvalidStateError("event_sequence must be at least 2")
        _require_tuple(self.plan, PlanStep, "state.plan")
        _require_tuple(self.hypotheses, Hypothesis, "state.hypotheses")
        _require_tuple(self.actions, Action, "state.actions")
        _require_tuple(self.observations, Observation, "state.observations")
        _require_tuple(self.claims, Claim, "state.claims")
        _require_tuple(self.artifacts, ArtifactRef, "state.artifacts")
        _require_tuple(self.failures, RunFailure, "state.failures")
        _require_tuple(self.inputs, InteractionInput, "state.inputs")
        identity_fields = (
            (self.plan, "step_id", "state.plan"),
            (self.hypotheses, "hypothesis_id", "state.hypotheses"),
            (self.actions, "action_id", "state.actions"),
            (self.observations, "observation_id", "state.observations"),
            (self.claims, "claim_id", "state.claims"),
            (self.artifacts, "artifact_id", "state.artifacts"),
            (self.inputs, "input_id", "state.inputs"),
        )
        for values, attribute, field_name in identity_fields:
            _require_unique_attribute(values, attribute, field_name)
        action_ids = {action.action_id for action in self.actions}
        if any(observation.action_id not in action_ids for observation in self.observations):
            raise InvalidStateError("state observations must reference known actions")
        if self.stop_reason is not None:
            _require_instance(self.stop_reason, StopReason, "state.stop_reason")
        if self.revision == 0:
            if self.phase is not RunPhase.ORIENT:
                raise InvalidStateError("revision zero must be in orient")
            collections = (
                self.plan,
                self.hypotheses,
                self.actions,
                self.observations,
                self.claims,
                self.artifacts,
                self.failures,
                self.inputs,
            )
            if any(collections):
                raise InvalidStateError("revision zero must have empty collections")
            usage = (
                self.budget.steps_used,
                self.budget.model_calls_used,
                self.budget.tool_calls_used,
            )
            if any(usage):
                raise InvalidStateError("revision zero must have zero budget usage")
            if self.stop_reason is not None:
                raise InvalidStateError("revision zero cannot have a stop reason")
        if self.phase is RunPhase.WAITING_INPUT:
            if self.stop_reason is not StopReason.NEEDS_INPUT:
                raise InvalidStateError("waiting_input requires needs_input")
        elif self.phase is RunPhase.COMPLETED:
            if self.stop_reason is not StopReason.COMPLETED:
                raise InvalidStateError("completed requires completed")
        elif self.phase is RunPhase.CANCELLED:
            if self.stop_reason is not StopReason.CANCELLED:
                raise InvalidStateError("cancelled requires cancelled")
        elif self.phase is RunPhase.FAILED:
            allowed = {
                StopReason.BUDGET_EXHAUSTED,
                StopReason.POLICY_BLOCKED,
                StopReason.FAILED,
            }
            if self.stop_reason not in allowed:
                raise InvalidStateError("failed requires a failure stop reason")
        elif self.stop_reason is not None:
            raise InvalidStateError("only paused or terminal states can have a stop reason")


@dataclass(frozen=True, slots=True)
class HarnessEvent:
    run_id: str
    sequence: int
    state_revision: int
    kind: str
    data: Mapping[str, str]

    def __post_init__(self) -> None:
        _require_text(self.run_id, "event.run_id")
        _require_text(self.kind, "event.kind")
        if type(self.sequence) is not int or type(self.state_revision) is not int:
            raise HarnessProtocolError("event sequence and revision must be integers")
        if self.sequence <= 0 or self.state_revision < 0:
            raise HarnessProtocolError("event sequence and revision are invalid")
        if not isinstance(self.data, Mapping):
            raise HarnessProtocolError("event.data must be a mapping")
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in self.data.items()):
            raise HarnessProtocolError("event.data keys and values must be strings")
        object.__setattr__(self, "data", MappingProxyType(dict(self.data)))


@dataclass(frozen=True, slots=True)
class KernelUpdate:
    state: AgentRunState
    events: tuple[HarnessEvent, ...]

    def __post_init__(self) -> None:
        _require_instance(self.state, AgentRunState, "kernel_update.state")
        _require_tuple(self.events, HarnessEvent, "kernel_update.events")
        if not self.events:
            raise InvalidStateError("kernel_update.events cannot be empty")
        if any(event.run_id != self.state.run_id for event in self.events):
            raise InvalidStateError("kernel update event run_id must match state")
        if any(event.state_revision != self.state.revision for event in self.events):
            raise InvalidStateError("kernel update event revision must match state")
        sequences = tuple(event.sequence for event in self.events)
        expected = tuple(range(sequences[0], sequences[0] + len(sequences)))
        if sequences != expected:
            raise InvalidStateError("kernel update event sequences must be contiguous")
        if sequences[-1] != self.state.event_sequence:
            raise InvalidStateError("kernel update must end at state.event_sequence")
