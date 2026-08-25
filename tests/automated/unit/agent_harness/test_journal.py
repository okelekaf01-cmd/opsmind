from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier

import pytest

from src.agent_harness import (
    BudgetLedger,
    HarnessKernel,
    InvalidStateError,
    NodeResult,
    Objective,
    RunPhase,
    StatePatch,
    TaskKind,
    TransitionProposal,
)
from src.agent_harness.journal import (
    InMemoryRunJournal,
    InvalidJournalUpdateError,
    RunAlreadyExistsError,
    RunNotFoundError,
    RunRevisionConflictError,
)


def _started(run_id: str = "journal-run"):
    return HarnessKernel().start(
        run_id=run_id,
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate net revenue"),
        budget=BudgetLedger(max_steps=4, max_model_calls=0, max_tool_calls=0),
    )


def _planned(started):
    return HarnessKernel().apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
    )


def test_create_then_read_returns_the_immutable_start_state_and_events() -> None:
    journal = InMemoryRunJournal()
    initial = _started()

    created = journal.create(initial)

    assert created is initial.state
    assert journal.snapshot(initial.state.run_id) is initial.state
    assert journal.events(initial.state.run_id) == initial.events


def test_create_rejects_duplicate_run_ids() -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)

    with pytest.raises(RunAlreadyExistsError):
        journal.create(initial)


def test_unknown_run_operations_are_rejected() -> None:
    journal = InMemoryRunJournal()

    with pytest.raises(RunNotFoundError):
        journal.snapshot("missing")
    with pytest.raises(RunNotFoundError):
        journal.events("missing")
    with pytest.raises(RunNotFoundError):
        journal.commit(0, _planned(_started("missing")))


def test_commit_appends_contiguous_events_and_advances_the_snapshot() -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)
    update = _planned(initial)

    committed = journal.commit(initial.state.revision, update)

    assert committed is update.state
    assert journal.snapshot(initial.state.run_id) is update.state
    assert [event.sequence for event in journal.events(initial.state.run_id)] == [1, 2, 3, 4]


def test_commit_rejects_a_stale_revision_without_appending_events() -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)
    update = _planned(initial)
    journal.commit(initial.state.revision, update)

    with pytest.raises(RunRevisionConflictError):
        journal.commit(initial.state.revision, update)

    assert journal.snapshot(initial.state.run_id) is update.state
    assert [event.sequence for event in journal.events(initial.state.run_id)] == [1, 2, 3, 4]


def test_duplicate_terminal_update_conflicts_and_keeps_one_terminal_event() -> None:
    kernel = HarnessKernel()
    initial = kernel.start(
        run_id="terminal-run",
        task_kind=TaskKind.ASK,
        objective=Objective("Give an answer"),
        budget=BudgetLedger(max_steps=3, max_model_calls=0, max_tool_calls=0),
    )
    journal = InMemoryRunJournal()
    journal.create(initial)
    synthesizing = kernel.apply(
        initial.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.SYNTHESIZE)),
    )
    journal.commit(initial.state.revision, synthesizing)
    completed = kernel.apply(
        synthesizing.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.COMPLETED)),
    )

    journal.commit(synthesizing.state.revision, completed)

    with pytest.raises(RunRevisionConflictError):
        journal.commit(synthesizing.state.revision, completed)

    assert [event.kind for event in journal.events("terminal-run")].count("run.completed") == 1


def test_two_concurrent_commits_from_one_snapshot_have_exactly_one_winner() -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)
    update = _planned(initial)
    barrier = Barrier(2)

    def commit_once() -> str:
        barrier.wait()
        try:
            journal.commit(initial.state.revision, update)
        except RunRevisionConflictError:
            return "conflict"
        return "committed"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: commit_once(), range(2)))

    assert sorted(outcomes) == ["committed", "conflict"]
    assert journal.snapshot(initial.state.run_id) is update.state
    assert [event.sequence for event in journal.events(initial.state.run_id)] == [1, 2, 3, 4]


@pytest.mark.parametrize(
    "tampered_update",
    [
        lambda update: replace(update, state=replace(update.state, task_kind=TaskKind.ASK)),
        lambda update: replace(update, state=replace(update.state, objective=Objective("Different goal"))),
        lambda update: replace(
            update,
            events=(replace(update.events[0], sequence=99),) + update.events[1:],
        ),
        lambda update: replace(
            update,
            events=(replace(update.events[0], state_revision=0),) + update.events[1:],
        ),
        lambda update: replace(update, state=replace(update.state, event_sequence=99)),
    ],
)
def test_commit_rejects_identity_and_sequence_tampering(tampered_update) -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)
    update = _planned(initial)

    with pytest.raises((InvalidJournalUpdateError, InvalidStateError)):
        journal.commit(initial.state.revision, tampered_update(update))

    assert journal.snapshot(initial.state.run_id) is initial.state
    assert journal.events(initial.state.run_id) == initial.events


def test_create_rejects_non_initial_revision_and_invalid_start_sequence() -> None:
    initial = _started()
    journal = InMemoryRunJournal()

    with pytest.raises((InvalidJournalUpdateError, InvalidStateError)):
        journal.create(replace(initial, state=replace(initial.state, revision=1)))
    with pytest.raises((InvalidJournalUpdateError, InvalidStateError)):
        journal.create(
            replace(initial, events=(replace(initial.events[0], sequence=2),) + initial.events[1:])
        )


@pytest.mark.parametrize(
    "tampered_budget",
    [
        BudgetLedger(
            max_steps=99,
            max_model_calls=0,
            max_tool_calls=0,
            steps_used=1,
        ),
        BudgetLedger(
            max_steps=4,
            max_model_calls=0,
            max_tool_calls=0,
            steps_used=0,
        ),
    ],
)
def test_commit_rejects_budget_limit_changes_and_usage_rollback(
    tampered_budget: BudgetLedger,
) -> None:
    journal = InMemoryRunJournal()
    initial = _started()
    journal.create(initial)
    update = _planned(initial)
    tampered = replace(
        update,
        state=replace(update.state, budget=tampered_budget),
    )

    with pytest.raises(InvalidJournalUpdateError):
        journal.commit(initial.state.revision, tampered)

    assert journal.snapshot(initial.state.run_id) is initial.state
    assert journal.events(initial.state.run_id) == initial.events
