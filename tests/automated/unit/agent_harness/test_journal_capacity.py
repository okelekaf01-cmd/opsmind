from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from src.agent_harness import (
    BudgetLedger,
    HarnessKernel,
    NodeResult,
    Objective,
    RunPhase,
    StatePatch,
    TaskKind,
    TransitionProposal,
)
from src.agent_harness.journal import (
    InMemoryRunJournal,
    RunCapacityError,
    RunNotFoundError,
)


def _started(run_id: str):
    return HarnessKernel().start(
        run_id=run_id,
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate capacity behavior"),
        budget=BudgetLedger(max_steps=4, max_model_calls=0, max_tool_calls=0),
    )


def _complete(journal: InMemoryRunJournal, run_id: str) -> None:
    kernel = HarnessKernel()
    started = _started(run_id)
    journal.create(started)
    synthesizing = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.SYNTHESIZE)),
    )
    journal.commit(started.state.revision, synthesizing)
    completed = kernel.apply(
        synthesizing.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.COMPLETED)),
    )
    journal.commit(synthesizing.state.revision, completed)


def _wait_for_input(journal: InMemoryRunJournal, run_id: str) -> None:
    kernel = HarnessKernel()
    started = _started(run_id)
    journal.create(started)
    planned = kernel.apply(
        started.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
    )
    journal.commit(started.state.revision, planned)
    waiting = kernel.apply(
        planned.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.WAITING_INPUT)),
    )
    journal.commit(planned.state.revision, waiting)


@pytest.mark.parametrize("max_runs", [0, -1, True, 1.5, "2", None])
def test_capacity_requires_a_strict_positive_integer(max_runs: object) -> None:
    with pytest.raises(ValueError, match="max_runs must be a positive integer"):
        InMemoryRunJournal(max_runs=max_runs)  # type: ignore[arg-type]


def test_create_evicts_the_oldest_terminal_run_and_its_events() -> None:
    journal = InMemoryRunJournal(max_runs=3)
    _complete(journal, "oldest-terminal")
    _complete(journal, "newer-terminal")
    journal.create(_started("active-run"))

    journal.create(_started("new-run"))

    with pytest.raises(RunNotFoundError):
        journal.snapshot("oldest-terminal")
    with pytest.raises(RunNotFoundError):
        journal.events("oldest-terminal")
    assert journal.snapshot("newer-terminal").phase is RunPhase.COMPLETED
    assert journal.snapshot("active-run").phase is RunPhase.ORIENT
    assert journal.snapshot("new-run").phase is RunPhase.ORIENT


def test_create_never_evicts_active_or_waiting_runs_when_a_terminal_exists() -> None:
    journal = InMemoryRunJournal(max_runs=3)
    journal.create(_started("active-run"))
    _wait_for_input(journal, "waiting-run")
    _complete(journal, "terminal-run")

    journal.create(_started("replacement-run"))

    assert journal.snapshot("active-run").phase is RunPhase.ORIENT
    assert journal.snapshot("waiting-run").phase is RunPhase.WAITING_INPUT
    assert journal.snapshot("replacement-run").phase is RunPhase.ORIENT
    with pytest.raises(RunNotFoundError):
        journal.snapshot("terminal-run")


def test_create_raises_when_capacity_contains_no_terminal_run() -> None:
    journal = InMemoryRunJournal(max_runs=2)
    journal.create(_started("active-run"))
    _wait_for_input(journal, "waiting-run")

    with pytest.raises(RunCapacityError, match="active or waiting"):
        journal.create(_started("blocked-run"))

    assert journal.snapshot("active-run").phase is RunPhase.ORIENT
    assert journal.snapshot("waiting-run").phase is RunPhase.WAITING_INPUT
    with pytest.raises(RunNotFoundError):
        journal.snapshot("blocked-run")


def test_concurrent_creates_do_not_exceed_the_capacity() -> None:
    max_runs = 4
    run_ids = [f"run-{index}" for index in range(8)]
    journal = InMemoryRunJournal(max_runs=max_runs)
    barrier = Barrier(len(run_ids))

    def create_once(run_id: str) -> tuple[str, str]:
        barrier.wait()
        try:
            journal.create(_started(run_id))
        except RunCapacityError:
            return run_id, "capacity"
        return run_id, "created"

    with ThreadPoolExecutor(max_workers=len(run_ids)) as executor:
        outcomes = list(executor.map(create_once, run_ids))

    created_ids = [run_id for run_id, outcome in outcomes if outcome == "created"]
    assert len(created_ids) == max_runs
    assert sum(outcome == "capacity" for _, outcome in outcomes) == len(run_ids) - max_runs
    for run_id in created_ids:
        assert journal.snapshot(run_id).phase is RunPhase.ORIENT
