"""Thread-safe in-memory journal for immutable Harness run updates."""

from __future__ import annotations

from threading import Lock

from .protocol import AgentRunState, HarnessEvent, KernelUpdate, RunPhase


class RunAlreadyExistsError(RuntimeError):
    """A journal already contains a run with the requested identifier."""


class RunNotFoundError(KeyError):
    """The requested run is not present in the journal."""


class RunRevisionConflictError(RuntimeError):
    """A caller attempted to commit from a stale run revision."""


class InvalidJournalUpdateError(ValueError):
    """A KernelUpdate is inconsistent with the journal commit contract."""


class RunCapacityError(RuntimeError):
    """The journal has no terminal run available to evict for a new run."""


_TERMINAL_PHASES = frozenset({RunPhase.COMPLETED, RunPhase.FAILED, RunPhase.CANCELLED})


class InMemoryRunJournal:
    """Atomically publish immutable Kernel updates for independently keyed runs."""

    def __init__(self, max_runs: int = 256) -> None:
        if type(max_runs) is not int or max_runs <= 0:
            raise ValueError("max_runs must be a positive integer")
        self._lock = Lock()
        self._max_runs = max_runs
        self._states: dict[str, AgentRunState] = {}
        self._events: dict[str, tuple[HarnessEvent, ...]] = {}

    def create(self, initial: KernelUpdate) -> AgentRunState:
        """Create a run from its revision-zero start update."""
        self._validate_initial(initial)
        run_id = initial.state.run_id
        with self._lock:
            if run_id in self._states:
                raise RunAlreadyExistsError(f"run already exists: {run_id}")
            if len(self._states) >= self._max_runs:
                self._evict_oldest_terminal_run()
            self._states[run_id] = initial.state
            self._events[run_id] = initial.events
            return initial.state

    def commit(self, expected_revision: int, update: KernelUpdate) -> AgentRunState:
        """Commit one next revision only when the caller observed the current revision."""
        if type(expected_revision) is not int or expected_revision < 0:
            raise InvalidJournalUpdateError("expected_revision must be a non-negative integer")
        if not isinstance(update, KernelUpdate):
            raise InvalidJournalUpdateError("update must be a KernelUpdate")

        run_id = update.state.run_id
        with self._lock:
            current = self._states.get(run_id)
            if current is None:
                raise RunNotFoundError(run_id)
            if expected_revision != current.revision:
                raise RunRevisionConflictError(
                    f"run {run_id} is at revision {current.revision}, not {expected_revision}"
                )
            if current.phase in _TERMINAL_PHASES:
                raise InvalidJournalUpdateError("terminal runs cannot receive further updates")
            self._validate_commit(current, update)
            self._states[run_id] = update.state
            self._events[run_id] = self._events[run_id] + update.events
            return update.state

    def snapshot(self, run_id: str) -> AgentRunState:
        """Return the latest immutable state for a run."""
        with self._lock:
            try:
                return self._states[run_id]
            except KeyError as error:
                raise RunNotFoundError(run_id) from error

    def events(self, run_id: str) -> tuple[HarnessEvent, ...]:
        """Return the ordered immutable event history for a run."""
        with self._lock:
            try:
                return self._events[run_id]
            except KeyError as error:
                raise RunNotFoundError(run_id) from error

    def _evict_oldest_terminal_run(self) -> None:
        """Evict the oldest completed run while holding the journal lock."""
        for run_id, state in self._states.items():
            if state.phase in _TERMINAL_PHASES:
                del self._states[run_id]
                del self._events[run_id]
                return
        raise RunCapacityError(
            f"journal capacity {self._max_runs} is occupied by active or waiting runs"
        )

    @staticmethod
    def _validate_initial(initial: KernelUpdate) -> None:
        if not isinstance(initial, KernelUpdate):
            raise InvalidJournalUpdateError("initial must be a KernelUpdate")
        state = initial.state
        if state.revision != 0:
            raise InvalidJournalUpdateError("initial state must have revision 0")
        if tuple(event.kind for event in initial.events) != (
            "run.started",
            "phase.entered",
        ):
            raise InvalidJournalUpdateError("initial update must contain start events")
        InMemoryRunJournal._validate_events(
            state=state,
            events=initial.events,
            first_sequence=1,
            expected_revision=0,
        )

    @staticmethod
    def _validate_commit(current: AgentRunState, update: KernelUpdate) -> None:
        candidate = update.state
        if candidate.revision != current.revision + 1:
            raise InvalidJournalUpdateError("candidate revision must advance by exactly one")
        if (
            candidate.schema_version != current.schema_version
            or candidate.run_id != current.run_id
            or candidate.task_kind is not current.task_kind
            or candidate.objective != current.objective
        ):
            raise InvalidJournalUpdateError("candidate run identity must remain unchanged")
        current_budget = current.budget
        candidate_budget = candidate.budget
        if (
            candidate_budget.max_steps != current_budget.max_steps
            or candidate_budget.max_model_calls != current_budget.max_model_calls
            or candidate_budget.max_tool_calls != current_budget.max_tool_calls
        ):
            raise InvalidJournalUpdateError("run budget limits must remain unchanged")
        if (
            candidate_budget.steps_used < current_budget.steps_used
            or candidate_budget.model_calls_used < current_budget.model_calls_used
            or candidate_budget.tool_calls_used < current_budget.tool_calls_used
        ):
            raise InvalidJournalUpdateError("run budget usage cannot move backwards")
        node_events = sum(event.kind == "node.applied" for event in update.events)
        if node_events > 1:
            raise InvalidJournalUpdateError("one revision can apply at most one node")
        if candidate_budget.steps_used != current_budget.steps_used + node_events:
            raise InvalidJournalUpdateError("step usage must match the committed node event")
        InMemoryRunJournal._validate_events(
            state=candidate,
            events=update.events,
            first_sequence=current.event_sequence + 1,
            expected_revision=candidate.revision,
        )

    @staticmethod
    def _validate_events(
        *,
        state: AgentRunState,
        events: tuple[HarnessEvent, ...],
        first_sequence: int,
        expected_revision: int,
    ) -> None:
        if not events:
            raise InvalidJournalUpdateError("a journal update must contain at least one event")
        expected_sequences = range(first_sequence, first_sequence + len(events))
        for event, expected_sequence in zip(events, expected_sequences):
            if event.run_id != state.run_id:
                raise InvalidJournalUpdateError("event run_id must match the state run_id")
            if event.sequence != expected_sequence:
                raise InvalidJournalUpdateError("event sequences must be contiguous")
            if event.state_revision != expected_revision:
                raise InvalidJournalUpdateError("event revision must match the state revision")
        if state.event_sequence != first_sequence + len(events) - 1:
            raise InvalidJournalUpdateError("state event_sequence must match the final event")
