"""Pure state reducer for the first Agent Harness stage."""

from __future__ import annotations

from dataclasses import replace
from typing import Iterable

from .protocol import (
    AgentRunState,
    BudgetExceededError,
    BudgetLedger,
    HarnessEvent,
    HarnessProtocolError,
    InvalidStateError,
    IllegalTransitionError,
    InteractionInput,
    InteractionRequiredError,
    KernelUpdate,
    NodeResult,
    Objective,
    RunPhase,
    RunFailure,
    StatePatch,
    StopReason,
    TaskKind,
    TerminalStateError,
)


_TERMINAL_PHASES = frozenset({RunPhase.COMPLETED, RunPhase.FAILED, RunPhase.CANCELLED})
_ALLOWED_TRANSITIONS = {
    RunPhase.ORIENT: frozenset(
        {RunPhase.CLARIFY, RunPhase.PLAN, RunPhase.SYNTHESIZE, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.CLARIFY: frozenset(
        {RunPhase.WAITING_INPUT, RunPhase.PLAN, RunPhase.SYNTHESIZE, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.WAITING_INPUT: frozenset({RunPhase.CLARIFY, RunPhase.PLAN, RunPhase.CANCELLED}),
    RunPhase.PLAN: frozenset(
        {RunPhase.EXPLORE, RunPhase.EXECUTE, RunPhase.WAITING_INPUT, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.EXPLORE: frozenset(
        {RunPhase.PLAN, RunPhase.EXECUTE, RunPhase.VERIFY, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.EXECUTE: frozenset(
        {RunPhase.EXECUTE, RunPhase.REPAIR, RunPhase.VERIFY, RunPhase.PLAN, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.REPAIR: frozenset({RunPhase.EXECUTE, RunPhase.PLAN, RunPhase.FAILED, RunPhase.CANCELLED}),
    RunPhase.VERIFY: frozenset(
        {RunPhase.SYNTHESIZE, RunPhase.PLAN, RunPhase.EXPLORE, RunPhase.EXECUTE, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.SYNTHESIZE: frozenset(
        {RunPhase.LEARN, RunPhase.COMPLETED, RunPhase.FAILED, RunPhase.CANCELLED}
    ),
    RunPhase.LEARN: frozenset({RunPhase.COMPLETED, RunPhase.FAILED, RunPhase.CANCELLED}),
}


class HarnessKernel:
    """Reduce typed node results without retaining run-specific state."""

    def start(
        self,
        *,
        run_id: str,
        task_kind: TaskKind,
        objective: Objective,
        budget: BudgetLedger,
    ) -> KernelUpdate:
        if not isinstance(budget, BudgetLedger):
            raise HarnessProtocolError("budget must be BudgetLedger")
        if budget.steps_used or budget.model_calls_used or budget.tool_calls_used:
            raise InvalidStateError("start requires zero budget usage")
        state = AgentRunState(
            schema_version=1,
            run_id=run_id,
            task_kind=task_kind,
            phase=RunPhase.ORIENT,
            objective=objective,
            revision=0,
            event_sequence=2,
            budget=budget,
        )
        return KernelUpdate(
            state=state,
            events=(
                HarnessEvent(run_id, 1, 0, "run.started", {"task_kind": task_kind.value}),
                HarnessEvent(run_id, 2, 0, "phase.entered", {"phase": RunPhase.ORIENT.value}),
            ),
        )

    def apply(self, state: AgentRunState, result: NodeResult) -> KernelUpdate:
        if not isinstance(state, AgentRunState):
            raise InvalidStateError("state must be AgentRunState")
        if not isinstance(result, NodeResult):
            raise HarnessProtocolError("result must be NodeResult")
        if state.phase in _TERMINAL_PHASES:
            raise TerminalStateError("terminal runs cannot be advanced")
        if state.phase is RunPhase.WAITING_INPUT:
            raise InteractionRequiredError("waiting_input requires resume with user input")
        target_phase = result.transition.phase
        allowed = _ALLOWED_TRANSITIONS.get(state.phase, frozenset())
        if target_phase not in allowed:
            raise IllegalTransitionError(
                f"{state.phase.value} cannot transition to {target_phase.value}"
            )
        stop_reason = self._resolve_stop_reason(result.transition.phase, result.transition.stop_reason)
        self._validate_patch_ids(state, result.patch)
        try:
            next_budget = state.budget.consume(
                steps=1,
                model_calls=result.model_calls,
                tool_calls=result.tool_calls,
            )
        except BudgetExceededError:
            return self._fail_for_exhausted_budget(state, self._exhausted_resource(
                state.budget, steps=1, model_calls=result.model_calls, tool_calls=result.tool_calls,
            ))
        event_specs = self._patch_event_specs(
            state,
            result.patch,
            target_phase,
            result.progress,
        )
        if result.model_calls or result.tool_calls:
            event_specs += (
                (
                    "budget.consumed",
                    {
                        "model_calls": str(result.model_calls),
                        "tool_calls": str(result.tool_calls),
                        "model_calls_used": str(next_budget.model_calls_used),
                        "tool_calls_used": str(next_budget.tool_calls_used),
                    },
                ),
            )
        event_specs += self._phase_event_specs(target_phase)
        next_state = self._reduce(
            state,
            patch=result.patch,
            phase=target_phase,
            budget=next_budget,
            event_sequence=state.event_sequence + len(event_specs),
            stop_reason=stop_reason,
        )
        return KernelUpdate(
            state=next_state,
            events=tuple(self._events(next_state, event_specs, state.event_sequence)),
        )

    def record_usage(
        self,
        state: AgentRunState,
        *,
        model_calls: int = 0,
        tool_calls: int = 0,
    ) -> KernelUpdate:
        """Reserve effectful calls before execution without inventing a phase change.

        A failed or cancelled provider call still consumes its reservation.  The
        ordinary node step is charged separately by ``apply``.  This uses the
        existing State/Event schema and can be journaled before invoking I/O.
        """
        if not isinstance(state, AgentRunState):
            raise InvalidStateError("state must be AgentRunState")
        if state.phase in _TERMINAL_PHASES:
            raise TerminalStateError("terminal runs cannot consume resources")
        if state.phase is RunPhase.WAITING_INPUT:
            raise InteractionRequiredError("waiting_input requires explicit resume")
        if state.budget.steps_used >= state.budget.max_steps:
            return self._fail_for_exhausted_budget(state)
        try:
            budget = state.budget.consume(
                steps=0, model_calls=model_calls, tool_calls=tool_calls,
            )
        except BudgetExceededError:
            return self._fail_for_exhausted_budget(state, self._exhausted_resource(
                state.budget, model_calls=model_calls, tool_calls=tool_calls,
            ))
        if model_calls == 0 and tool_calls == 0:
            raise HarnessProtocolError("a reservation must consume a resource")
        specs = (("budget.consumed", {
            "model_calls": str(model_calls),
            "tool_calls": str(tool_calls),
            "model_calls_used": str(budget.model_calls_used),
            "tool_calls_used": str(budget.tool_calls_used),
        }),)
        updated = self._reduce(
            state, patch=StatePatch(), phase=state.phase, budget=budget,
            event_sequence=state.event_sequence + 1, stop_reason=None,
        )
        return KernelUpdate(
            state=updated,
            events=tuple(self._events(updated, specs, state.event_sequence)),
        )

    def resume(
        self,
        state: AgentRunState,
        user_input: InteractionInput,
        next_phase: RunPhase = RunPhase.PLAN,
    ) -> KernelUpdate:
        if not isinstance(state, AgentRunState):
            raise InvalidStateError("state must be AgentRunState")
        if not isinstance(user_input, InteractionInput):
            raise HarnessProtocolError("user_input must be InteractionInput")
        if not isinstance(next_phase, RunPhase):
            raise HarnessProtocolError("next_phase must be RunPhase")
        if state.phase is not RunPhase.WAITING_INPUT:
            raise IllegalTransitionError("only waiting_input runs can resume")
        if next_phase not in {RunPhase.CLARIFY, RunPhase.PLAN}:
            raise IllegalTransitionError(
                f"waiting_input cannot resume to {next_phase.value}"
            )
        event_specs = (
            ("interaction.resumed", {"input_id": user_input.input_id}),
            (
                "phase.changed",
                {"from_phase": state.phase.value, "to_phase": next_phase.value},
            ),
        )
        next_state = self._reduce(
            state,
            patch=StatePatch(),
            phase=next_phase,
            budget=state.budget,
            event_sequence=state.event_sequence + len(event_specs),
            stop_reason=None,
            append_inputs=(user_input,),
        )
        return KernelUpdate(
            state=next_state,
            events=tuple(self._events(next_state, event_specs, state.event_sequence)),
        )

    @staticmethod
    def _exhausted_resource(
        budget: BudgetLedger, *, steps: int = 0, model_calls: int = 0, tool_calls: int = 0,
    ) -> str:
        for name, amount in (("steps", steps), ("model_calls", model_calls), ("tool_calls", tool_calls)):
            if getattr(budget, f"{name}_used") + amount > getattr(budget, f"max_{name}"):
                return name
        raise HarnessProtocolError("no budget resource is exhausted")

    def _fail_for_exhausted_budget(self, state: AgentRunState, resource: str = "steps") -> KernelUpdate:
        message = (
            "Step budget exhausted before node application" if resource == "steps"
            else f"{resource} budget exhausted before execution"
        )
        failure = RunFailure("budget_exhausted", message)
        event_specs = (
            ("budget.exhausted", {"budget": resource}),
            ("failure.recorded", {"code": failure.code}),
            (
                "phase.changed",
                {"from_phase": state.phase.value, "to_phase": RunPhase.FAILED.value},
            ),
            ("run.failed", {}),
        )
        next_state = self._reduce(
            state,
            patch=StatePatch(append_failures=(failure,)),
            phase=RunPhase.FAILED,
            budget=state.budget,
            event_sequence=state.event_sequence + len(event_specs),
            stop_reason=StopReason.BUDGET_EXHAUSTED,
        )
        return KernelUpdate(
            state=next_state,
            events=tuple(self._events(next_state, event_specs, state.event_sequence)),
        )

    def cancel(self, state: AgentRunState, *, reason: str | None = None) -> KernelUpdate:
        if not isinstance(state, AgentRunState):
            raise InvalidStateError("state must be AgentRunState")
        if state.phase in _TERMINAL_PHASES:
            raise TerminalStateError("terminal runs cannot be cancelled")
        if reason is not None:
            if not isinstance(reason, str) or not reason.strip():
                raise HarnessProtocolError("cancellation reason must be a non-empty string")
        event_specs = (
            (
                "phase.changed",
                {"from_phase": state.phase.value, "to_phase": RunPhase.CANCELLED.value},
            ),
            ("run.cancelled", {} if reason is None else {"reason": reason}),
        )
        next_state = self._reduce(
            state,
            patch=StatePatch(),
            phase=RunPhase.CANCELLED,
            budget=state.budget,
            event_sequence=state.event_sequence + len(event_specs),
            stop_reason=StopReason.CANCELLED,
        )
        return KernelUpdate(
            state=next_state,
            events=tuple(self._events(next_state, event_specs, state.event_sequence)),
        )

    @staticmethod
    def _reduce(
        state: AgentRunState,
        *,
        patch: StatePatch,
        phase: RunPhase,
        budget: BudgetLedger,
        event_sequence: int,
        stop_reason: StopReason | None,
        append_inputs: tuple[InteractionInput, ...] = (),
    ) -> AgentRunState:
        return replace(
            state,
            phase=phase,
            revision=state.revision + 1,
            event_sequence=event_sequence,
            budget=budget,
            plan=state.plan if patch.replace_plan is None else patch.replace_plan,
            hypotheses=state.hypotheses + patch.append_hypotheses,
            actions=state.actions + patch.append_actions,
            observations=state.observations + patch.append_observations,
            claims=state.claims + patch.append_claims,
            artifacts=state.artifacts + patch.append_artifacts,
            failures=state.failures + patch.append_failures,
            inputs=state.inputs + append_inputs,
            stop_reason=stop_reason,
        )

    @staticmethod
    def _patch_event_specs(
        state: AgentRunState,
        patch: StatePatch,
        target_phase: RunPhase,
        progress: str | None,
    ) -> tuple[tuple[str, dict[str, str]], ...]:
        phase_data = {"from_phase": state.phase.value, "to_phase": target_phase.value}
        specs: list[tuple[str, dict[str, str]]] = [("node.applied", phase_data)]
        if progress is not None:
            specs.append(("progress.updated", {"progress": progress}))
        if patch.replace_plan is not None:
            specs.append(("plan.replaced", {"count": str(len(patch.replace_plan))}))
        specs.extend(("hypothesis.recorded", {"hypothesis_id": value.hypothesis_id}) for value in patch.append_hypotheses)
        specs.extend(("action.proposed", {"action_id": value.action_id}) for value in patch.append_actions)
        specs.extend(("observation.recorded", {"observation_id": value.observation_id}) for value in patch.append_observations)
        specs.extend(("claim.recorded", {"claim_id": value.claim_id}) for value in patch.append_claims)
        specs.extend(("artifact.recorded", {"artifact_id": value.artifact_id}) for value in patch.append_artifacts)
        specs.extend(("failure.recorded", {"code": value.code}) for value in patch.append_failures)
        if target_phase is not state.phase:
            specs.append(("phase.changed", phase_data))
        return tuple(specs)

    @staticmethod
    def _validate_patch_ids(state: AgentRunState, patch: StatePatch) -> None:
        if patch.replace_plan is not None:
            HarnessKernel._require_unique_ids(
                patch.replace_plan,
                "step_id",
                "plan step",
            )
        collections = (
            (state.hypotheses, patch.append_hypotheses, "hypothesis_id", "hypothesis"),
            (state.actions, patch.append_actions, "action_id", "action"),
            (state.observations, patch.append_observations, "observation_id", "observation"),
            (state.claims, patch.append_claims, "claim_id", "claim"),
            (state.artifacts, patch.append_artifacts, "artifact_id", "artifact"),
        )
        for existing, appended, field_name, label in collections:
            HarnessKernel._require_unique_ids(
                existing + appended,
                field_name,
                label,
            )
        action_ids = {action.action_id for action in state.actions + patch.append_actions}
        for observation in state.observations + patch.append_observations:
            if observation.action_id not in action_ids:
                raise InvalidStateError(
                    f"observation {observation.observation_id} references unknown action "
                    f"{observation.action_id}"
                )

    @staticmethod
    def _require_unique_ids(values: tuple, field_name: str, label: str) -> None:
        identifiers = tuple(getattr(value, field_name) for value in values)
        if len(identifiers) != len(set(identifiers)):
            raise InvalidStateError(f"{label} ids must be unique")

    @staticmethod
    def _phase_event_specs(phase: RunPhase) -> tuple[tuple[str, dict[str, str]], ...]:
        if phase is RunPhase.WAITING_INPUT:
            return (("interaction.required", {}),)
        terminal_events = {
            RunPhase.COMPLETED: "run.completed",
            RunPhase.FAILED: "run.failed",
            RunPhase.CANCELLED: "run.cancelled",
        }
        event_kind = terminal_events.get(phase)
        return () if event_kind is None else ((event_kind, {}),)

    @staticmethod
    def _resolve_stop_reason(
        phase: RunPhase,
        proposed: StopReason | None,
    ) -> StopReason | None:
        defaults = {
            RunPhase.WAITING_INPUT: StopReason.NEEDS_INPUT,
            RunPhase.COMPLETED: StopReason.COMPLETED,
            RunPhase.FAILED: StopReason.FAILED,
            RunPhase.CANCELLED: StopReason.CANCELLED,
        }
        expected = defaults.get(phase)
        if expected is None:
            if proposed is not None:
                raise InvalidStateError("active phases cannot have a stop reason")
            return None
        if phase is RunPhase.FAILED:
            allowed = {StopReason.BUDGET_EXHAUSTED, StopReason.POLICY_BLOCKED, StopReason.FAILED}
            if proposed is not None and proposed not in allowed:
                raise InvalidStateError("failed has an invalid stop reason")
            return StopReason.FAILED if proposed is None else proposed
        if proposed is not None and proposed is not expected:
            raise InvalidStateError(f"{phase.value} has an invalid stop reason")
        return expected

    @staticmethod
    def _events(
        state: AgentRunState,
        specs: Iterable[tuple[str, dict[str, str]]],
        sequence: int,
    ) -> Iterable[HarnessEvent]:
        for offset, (kind, payload) in enumerate(specs, start=1):
            yield HarnessEvent(
                run_id=state.run_id,
                sequence=sequence + offset,
                state_revision=state.revision,
                kind=kind,
                data=payload,
            )
