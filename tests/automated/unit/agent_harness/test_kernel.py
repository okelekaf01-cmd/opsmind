from __future__ import annotations

from dataclasses import replace

import pytest

from src.agent_harness import (
    Action,
    AgentRunState,
    ArtifactRef,
    BudgetExceededError,
    BudgetLedger,
    Claim,
    HarnessEvent,
    HarnessKernel,
    HarnessProtocolError,
    Hypothesis,
    IllegalTransitionError,
    InteractionInput,
    InteractionRequiredError,
    InvalidStateError,
    KernelUpdate,
    NodeResult,
    Objective,
    Observation,
    PlanStep,
    RunPhase,
    RunFailure,
    StatePatch,
    StopReason,
    TaskKind,
    TerminalStateError,
    TransitionProposal,
)


@pytest.mark.parametrize("resource", ["model_calls", "tool_calls"])
def test_call_reservations_preserve_phase_and_fail_before_exceeding_budget(resource: str) -> None:
    kernel = HarnessKernel()
    initial = kernel.start(
        run_id="reserved", task_kind=TaskKind.INVESTIGATION,
        objective=Objective("inspect local data"),
        budget=BudgetLedger(max_steps=3, max_model_calls=1, max_tool_calls=1),
    )
    reserved = kernel.record_usage(initial.state, **{resource: 1})
    assert reserved.state.phase is RunPhase.ORIENT
    assert reserved.state.budget.steps_used == 0
    assert getattr(reserved.state.budget, f"{resource}_used") == 1
    assert [event.kind for event in reserved.events] == ["budget.consumed"]
    exhausted = kernel.record_usage(reserved.state, **{resource: 1})
    assert exhausted.state.phase is RunPhase.FAILED
    assert exhausted.state.stop_reason is StopReason.BUDGET_EXHAUSTED
    assert exhausted.state.budget == reserved.state.budget
    assert exhausted.events[0].data["budget"] == resource


@pytest.mark.parametrize("amount", [-1, True, 1.5])
def test_call_reservations_reject_invalid_amounts(amount: object) -> None:
    kernel = HarnessKernel()
    initial = kernel.start(
        run_id="invalid-reservation", task_kind=TaskKind.INVESTIGATION,
        objective=Objective("inspect local data"),
        budget=BudgetLedger(max_steps=3, max_model_calls=1, max_tool_calls=1),
    )
    with pytest.raises(HarnessProtocolError):
        kernel.record_usage(initial.state, model_calls=amount)


def test_start_then_apply_advances_a_run_from_orient_to_plan() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-1",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Explain the revenue decrease"),
        budget=BudgetLedger(max_steps=3, max_model_calls=1, max_tool_calls=1),
    )

    assert started.state.phase is RunPhase.ORIENT
    assert started.state.revision == 0
    assert [event.kind for event in started.events] == ["run.started", "phase.entered"]
    assert [event.sequence for event in started.events] == [1, 2]

    updated = kernel.apply(
        started.state,
        NodeResult(
            patch=StatePatch(),
            transition=TransitionProposal(RunPhase.PLAN),
        ),
    )

    assert updated.state.phase is RunPhase.PLAN
    assert updated.state.revision == 1
    assert updated.state.budget.steps_used == 1
    assert [event.sequence for event in updated.events] == [3, 4]
    assert [event.kind for event in updated.events] == ["node.applied", "phase.changed"]


def test_apply_rejects_an_illegal_transition_without_changing_state() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-2",
        task_kind=TaskKind.ASK,
        objective=Objective("Answer a question"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    with pytest.raises(IllegalTransitionError, match="orient cannot transition to verify"):
        kernel.apply(
            started.state,
            NodeResult(
                patch=StatePatch(),
                transition=TransitionProposal(RunPhase.VERIFY),
            ),
        )

    assert started.state.phase is RunPhase.ORIENT
    assert started.state.revision == 0
    assert started.state.event_sequence == 2


def test_apply_reduces_explicit_patch_fields_and_records_domain_events() -> None:
    started = HarnessKernel().start(
        run_id="run-3",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate a metric"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    updated = HarnessKernel().apply(
        started.state,
        NodeResult(
            patch=StatePatch(
                replace_plan=(PlanStep("step-1", "Inspect the revenue table"),),
                append_hypotheses=(Hypothesis("hyp-1", "Refunds increased"),),
                append_actions=(Action("action-1", "inspect_catalog", "Find relevant columns"),),
                append_observations=(Observation("obs-1", "action-1", "refund_total is available"),),
                append_claims=(Claim("claim-1", "Refunds need investigation"),),
                append_artifacts=(ArtifactRef("artifact-1", "memory://catalog"),),
                append_failures=(RunFailure("partial_data", "Data is incomplete"),),
            ),
            transition=TransitionProposal(RunPhase.PLAN),
        ),
    )

    assert updated.state.plan == (PlanStep("step-1", "Inspect the revenue table"),)
    assert updated.state.hypotheses == (Hypothesis("hyp-1", "Refunds increased"),)
    assert updated.state.actions == (Action("action-1", "inspect_catalog", "Find relevant columns"),)
    assert updated.state.observations == (Observation("obs-1", "action-1", "refund_total is available"),)
    assert updated.state.claims == (Claim("claim-1", "Refunds need investigation"),)
    assert updated.state.artifacts == (ArtifactRef("artifact-1", "memory://catalog"),)
    assert updated.state.failures == (RunFailure("partial_data", "Data is incomplete"),)
    assert [event.kind for event in updated.events] == [
        "node.applied",
        "plan.replaced",
        "hypothesis.recorded",
        "action.proposed",
        "observation.recorded",
        "claim.recorded",
        "artifact.recorded",
        "failure.recorded",
        "phase.changed",
    ]


def test_waiting_input_has_a_resume_reason_and_can_return_to_plan() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-4",
        task_kind=TaskKind.ASK,
        objective=Objective("Resolve an ambiguous request"),
        budget=BudgetLedger(max_steps=4, max_model_calls=0, max_tool_calls=0),
    )
    clarifying = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.CLARIFY)),
    )

    waiting = kernel.apply(
        clarifying.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.WAITING_INPUT)),
    )

    assert waiting.state.phase is RunPhase.WAITING_INPUT
    assert waiting.state.stop_reason is StopReason.NEEDS_INPUT
    assert [event.kind for event in waiting.events] == [
        "node.applied",
        "phase.changed",
        "interaction.required",
    ]

    with pytest.raises(InteractionRequiredError):
        kernel.apply(
            waiting.state,
            NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
        )

    resumed = kernel.resume(
        waiting.state,
        InteractionInput("input-1", "Continue with net revenue"),
    )

    assert resumed.state.phase is RunPhase.PLAN
    assert resumed.state.stop_reason is None
    assert resumed.state.inputs == (InteractionInput("input-1", "Continue with net revenue"),)
    assert resumed.state.budget == waiting.state.budget
    assert resumed.state.revision == waiting.state.revision + 1
    assert [event.kind for event in resumed.events] == [
        "interaction.resumed",
        "phase.changed",
    ]
    assert [event.sequence for event in resumed.events] == [8, 9]
    assert all(event.state_revision == resumed.state.revision for event in resumed.events)


def test_resume_requires_input_a_waiting_state_and_an_allowed_target() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-resume-errors",
        task_kind=TaskKind.ASK,
        objective=Objective("Validate resume boundaries"),
        budget=BudgetLedger(max_steps=3, max_model_calls=0, max_tool_calls=0),
    )
    clarifying = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.CLARIFY)),
    )
    waiting = kernel.apply(
        clarifying.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.WAITING_INPUT)),
    )
    user_input = InteractionInput("input-errors", "Continue")

    with pytest.raises(HarnessProtocolError):
        InteractionInput("input-empty", "")
    with pytest.raises(HarnessProtocolError):
        kernel.resume(waiting.state, None)  # type: ignore[arg-type]
    with pytest.raises(IllegalTransitionError):
        kernel.resume(started.state, user_input)
    with pytest.raises(IllegalTransitionError):
        kernel.resume(waiting.state, user_input, RunPhase.EXECUTE)


def test_initial_state_enforces_lifecycle_invariants_and_zero_usage() -> None:
    objective = Objective("Validate initial state")
    empty_budget = BudgetLedger(max_steps=2, max_model_calls=2, max_tool_calls=2)

    with pytest.raises(InvalidStateError):
        AgentRunState(
            schema_version=1,
            run_id="run-low-sequence",
            task_kind=TaskKind.ASK,
            phase=RunPhase.PLAN,
            objective=objective,
            revision=1,
            event_sequence=1,
            budget=empty_budget,
        )
    with pytest.raises(InvalidStateError):
        AgentRunState(
            schema_version=1,
            run_id="run-wrong-initial-phase",
            task_kind=TaskKind.ASK,
            phase=RunPhase.PLAN,
            objective=objective,
            revision=0,
            event_sequence=2,
            budget=empty_budget,
        )
    with pytest.raises(InvalidStateError):
        AgentRunState(
            schema_version=1,
            run_id="run-nonempty-initial",
            task_kind=TaskKind.ASK,
            phase=RunPhase.ORIENT,
            objective=objective,
            revision=0,
            event_sequence=2,
            budget=empty_budget,
            plan=(PlanStep("initial-step", "Must not exist at revision zero"),),
        )
    with pytest.raises(InvalidStateError):
        HarnessKernel().start(
            run_id="run-used-budget",
            task_kind=TaskKind.ASK,
            objective=objective,
            budget=BudgetLedger(
                max_steps=2,
                max_model_calls=2,
                max_tool_calls=2,
                steps_used=1,
            ),
        )


def test_kernel_update_rejects_event_identity_revision_and_sequence_drift() -> None:
    started = HarnessKernel().start(
        run_id="run-update-validation",
        task_kind=TaskKind.ASK,
        objective=Objective("Validate committed events"),
        budget=BudgetLedger(max_steps=1, max_model_calls=0, max_tool_calls=0),
    )
    state = started.state

    with pytest.raises(InvalidStateError):
        KernelUpdate(
            state,
            (
                HarnessEvent("other-run", 1, 0, "run.started", {}),
                HarnessEvent(state.run_id, 2, 0, "phase.entered", {}),
            ),
        )
    with pytest.raises(InvalidStateError):
        KernelUpdate(
            state,
            (
                HarnessEvent(state.run_id, 1, 1, "run.started", {}),
                HarnessEvent(state.run_id, 2, 0, "phase.entered", {}),
            ),
        )
    with pytest.raises(InvalidStateError):
        KernelUpdate(
            replace(state, event_sequence=3),
            (
                HarnessEvent(state.run_id, 1, 0, "run.started", {}),
                HarnessEvent(state.run_id, 3, 0, "phase.entered", {}),
            ),
        )
    with pytest.raises(InvalidStateError):
        KernelUpdate(
            state,
            (HarnessEvent(state.run_id, 1, 0, "run.started", {}),),
        )
    with pytest.raises(InvalidStateError):
        KernelUpdate(state, ())


@pytest.mark.parametrize(
    "patch",
    [
        StatePatch(
            replace_plan=(
                PlanStep("duplicate", "First"),
                PlanStep("duplicate", "Second"),
            )
        ),
        StatePatch(
            append_hypotheses=(
                Hypothesis("duplicate", "First"),
                Hypothesis("duplicate", "Second"),
            )
        ),
        StatePatch(
            append_actions=(
                Action("duplicate", "inspect", "First"),
                Action("duplicate", "query", "Second"),
            )
        ),
        StatePatch(
            append_actions=(Action("action-ref", "inspect", "Provide reference"),),
            append_observations=(
                Observation("duplicate", "action-ref", "First"),
                Observation("duplicate", "action-ref", "Second"),
            ),
        ),
        StatePatch(
            append_claims=(
                Claim("duplicate", "First"),
                Claim("duplicate", "Second"),
            )
        ),
        StatePatch(
            append_artifacts=(
                ArtifactRef("duplicate", "memory://first"),
                ArtifactRef("duplicate", "memory://second"),
            )
        ),
    ],
)
def test_reducer_rejects_duplicate_entity_ids_without_changing_state(
    patch: StatePatch,
) -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-duplicate-ids",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Validate entity identity"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    with pytest.raises(InvalidStateError):
        kernel.apply(
            started.state,
            NodeResult(patch, TransitionProposal(RunPhase.PLAN)),
        )

    assert started.state.revision == 0
    assert started.state.event_sequence == 2


def test_reducer_validates_ids_across_state_and_observation_action_references() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-cross-state-ids",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Validate cross-state identity"),
        budget=BudgetLedger(max_steps=3, max_model_calls=0, max_tool_calls=0),
    )
    planned = kernel.apply(
        started.state,
        NodeResult(
            StatePatch(append_actions=(Action("action-existing", "inspect", "Inspect"),)),
            TransitionProposal(RunPhase.PLAN),
        ),
    )

    with pytest.raises(InvalidStateError):
        kernel.apply(
            planned.state,
            NodeResult(
                StatePatch(
                    append_actions=(Action("action-existing", "query", "Duplicate"),)
                ),
                TransitionProposal(RunPhase.EXECUTE),
            ),
        )
    with pytest.raises(InvalidStateError):
        kernel.apply(
            planned.state,
            NodeResult(
                StatePatch(
                    append_observations=(
                        Observation("observation-missing", "unknown-action", "Invalid"),
                    )
                ),
                TransitionProposal(RunPhase.EXECUTE),
            ),
        )

    observed = kernel.apply(
        planned.state,
        NodeResult(
            StatePatch(
                append_observations=(
                    Observation("observation-valid", "action-existing", "Valid"),
                )
            ),
            TransitionProposal(RunPhase.EXECUTE),
        ),
    )

    assert planned.state.observations == ()
    assert observed.state.observations == (
        Observation("observation-valid", "action-existing", "Valid"),
    )


def test_synthesize_to_completed_emits_one_terminal_event() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-5",
        task_kind=TaskKind.ASK,
        objective=Objective("Give a direct answer"),
        budget=BudgetLedger(max_steps=3, max_model_calls=0, max_tool_calls=0),
    )
    synthesizing = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.SYNTHESIZE)),
    )

    completed = kernel.apply(
        synthesizing.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.COMPLETED)),
    )

    assert completed.state.phase is RunPhase.COMPLETED
    assert completed.state.stop_reason is StopReason.COMPLETED
    assert [event.kind for event in completed.events].count("run.completed") == 1

    with pytest.raises(TerminalStateError):
        kernel.apply(
            completed.state,
            NodeResult(StatePatch(), TransitionProposal(RunPhase.COMPLETED)),
        )


def test_cancel_transitions_a_nonterminal_run_once() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-6",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Stop this investigation"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    cancelled = kernel.cancel(started.state, reason="User requested cancellation")

    assert cancelled.state.phase is RunPhase.CANCELLED
    assert cancelled.state.stop_reason is StopReason.CANCELLED
    assert cancelled.state.revision == 1
    assert [event.kind for event in cancelled.events] == ["phase.changed", "run.cancelled"]
    assert cancelled.events[-1].data == {"reason": "User requested cancellation"}

    with pytest.raises(TerminalStateError):
        kernel.cancel(cancelled.state)


def test_exhausted_step_budget_fails_the_run_without_applying_the_next_node() -> None:
    kernel = HarnessKernel()
    started = kernel.start(
        run_id="run-7",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Use a bounded investigation"),
        budget=BudgetLedger(max_steps=1, max_model_calls=0, max_tool_calls=0),
    )
    planned = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
    )

    with pytest.raises(BudgetExceededError):
        planned.state.budget.consume(steps=1)

    exhausted = kernel.apply(
        planned.state,
        NodeResult(
            StatePatch(append_claims=(Claim("claim-2", "This must not be applied"),)),
            TransitionProposal(RunPhase.EXPLORE),
        ),
    )

    assert exhausted.state.phase is RunPhase.FAILED
    assert exhausted.state.stop_reason is StopReason.BUDGET_EXHAUSTED
    assert exhausted.state.claims == ()
    assert exhausted.state.failures == (
        RunFailure("budget_exhausted", "Step budget exhausted before node application"),
    )
    assert [event.kind for event in exhausted.events] == [
        "budget.exhausted",
        "failure.recorded",
        "phase.changed",
        "run.failed",
    ]


def test_kernel_reuse_keeps_run_state_and_event_sequences_isolated() -> None:
    kernel = HarnessKernel()
    first = kernel.start(
        run_id="run-8a",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate first metric"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )
    second = kernel.start(
        run_id="run-8b",
        task_kind=TaskKind.ASK,
        objective=Objective("Answer second question"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    first_updated = kernel.apply(
        first.state,
        NodeResult(
            StatePatch(replace_plan=(PlanStep("first-step", "Inspect first metric"),)),
            TransitionProposal(RunPhase.PLAN),
        ),
    )
    second_updated = kernel.apply(
        second.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
    )

    assert first_updated.state.run_id == "run-8a"
    assert second_updated.state.run_id == "run-8b"
    assert first_updated.state.plan == (PlanStep("first-step", "Inspect first metric"),)
    assert second_updated.state.plan == ()
    assert first_updated.state.revision == second_updated.state.revision == 1
    assert [event.sequence for event in first_updated.events] == [3, 4, 5]
    assert [event.sequence for event in second_updated.events] == [3, 4]


def test_public_values_reject_invalid_runtime_types() -> None:
    objective = Objective("Validate public values")
    budget = BudgetLedger(max_steps=1, max_model_calls=0, max_tool_calls=0)

    with pytest.raises(HarnessProtocolError):
        Objective(123)  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        BudgetLedger(max_steps=True, max_model_calls=0, max_tool_calls=0)
    with pytest.raises(HarnessProtocolError):
        StatePatch(append_claims=[Claim("claim-3", "List is mutable")])  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        StatePatch(append_claims=("not-a-claim",))  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        TransitionProposal("plan")  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        TransitionProposal(RunPhase.PLAN, "not-a-stop-reason")  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        NodeResult("not-a-patch", TransitionProposal(RunPhase.PLAN))  # type: ignore[arg-type]
    with pytest.raises(HarnessProtocolError):
        AgentRunState(
            schema_version=1,
            run_id="run-invalid",
            task_kind="ask",  # type: ignore[arg-type]
            phase=RunPhase.ORIENT,
            objective=objective,
            revision=0,
            event_sequence=0,
            budget=budget,
        )
    with pytest.raises(HarnessProtocolError):
        HarnessEvent("run-invalid", 1, 0, "event", {"count": 1})  # type: ignore[dict-item]
    with pytest.raises(HarnessProtocolError):
        KernelUpdate("not-a-state", ())  # type: ignore[arg-type]


def test_public_state_rejects_duplicate_ids_and_broken_observation_links() -> None:
    started = HarnessKernel().start(
        run_id="run-invalid-state",
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Validate state invariants"),
        budget=BudgetLedger(max_steps=2, max_model_calls=0, max_tool_calls=0),
    )

    with pytest.raises(InvalidStateError, match="state.inputs identifiers must be unique"):
        replace(
            started.state,
            revision=1,
            inputs=(
                InteractionInput("input-duplicate", "First"),
                InteractionInput("input-duplicate", "Second"),
            ),
        )

    with pytest.raises(InvalidStateError, match="reference known actions"):
        replace(
            started.state,
            revision=1,
            observations=(
                Observation("observation-orphan", "missing-action", "No source"),
            ),
        )


def test_cancel_rejects_non_string_reason_with_a_protocol_error() -> None:
    started = HarnessKernel().start(
        run_id="run-9",
        task_kind=TaskKind.ASK,
        objective=Objective("Validate cancellation"),
        budget=BudgetLedger(max_steps=1, max_model_calls=0, max_tool_calls=0),
    )

    with pytest.raises(HarnessProtocolError):
        HarnessKernel().cancel(started.state, reason=123)  # type: ignore[arg-type]


def test_progress_is_an_ordered_event_for_the_committed_revision() -> None:
    started = HarnessKernel().start(
        run_id="run-10",
        task_kind=TaskKind.ASK,
        objective=Objective("Report progress"),
        budget=BudgetLedger(max_steps=1, max_model_calls=0, max_tool_calls=0),
    )

    updated = HarnessKernel().apply(
        started.state,
        NodeResult(
            StatePatch(),
            TransitionProposal(RunPhase.PLAN),
            progress="Created an investigation plan",
        ),
    )

    assert updated.state.revision == 1
    assert [event.sequence for event in updated.events] == [3, 4, 5]
    assert [event.state_revision for event in updated.events] == [1, 1, 1]
    assert [event.kind for event in updated.events] == [
        "node.applied",
        "progress.updated",
        "phase.changed",
    ]
    assert updated.events[1].data == {"progress": "Created an investigation plan"}
