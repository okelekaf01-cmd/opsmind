"""Opt-in QueryRuntime sidecar backed by the Agent Harness journal."""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from typing import Any

from src.runtime.query_runtime import QueryExecutor, QueryOutcome, QueryRequest, QueryResult, RunContext

from .journal import InMemoryRunJournal, RunCapacityError, RunNotFoundError
from .kernel import HarnessKernel
from .legacy_react import LegacyReactNode
from .protocol import (
    AgentRunState,
    BudgetLedger,
    HarnessEvent,
    NodeResult,
    Objective,
    RunPhase,
    StatePatch,
    TaskKind,
    TransitionProposal,
)


_LOG = logging.getLogger(__name__)
_INVESTIGATE_MODE = "investigate"
_SIDECAR_BUDGET = BudgetLedger(
    max_steps=4,
    max_model_calls=0,
    max_tool_calls=0,
)
_FINALIZATION_CACHE_LIMIT = 256
LegacyEmit = Callable[[str, Mapping[str, Any]], None]


class HarnessFinalizationConflictError(RuntimeError):
    """A run received incompatible authoritative Runtime outcomes."""


_EVENT_MESSAGES = {
    "run.started": "Harness 调查已启动",
    "phase.entered": "Harness 已进入初始阶段",
    "node.applied": "Harness 状态已更新",
    "phase.changed": "Harness 执行阶段已切换",
    "interaction.required": "Harness 正在等待用户输入",
    "failure.recorded": "Harness 已记录执行失败",
    "run.completed": "Harness 调查已完成",
    "run.failed": "Harness 调查失败",
    "run.cancelled": "Harness 调查已取消",
}


class HarnessQueryExecutor:
    """Record best-effort investigation state while Runtime owns the final outcome."""

    def __init__(
        self,
        delegate: QueryExecutor,
        *,
        kernel: HarnessKernel | None = None,
        journal: InMemoryRunJournal,
    ) -> None:
        self._delegate = delegate
        self._kernel = HarnessKernel() if kernel is None else kernel
        self._journal = journal
        self._legacy_react = LegacyReactNode()
        self._lifecycle_lock = threading.RLock()
        self._finalized_outcomes: OrderedDict[str, QueryOutcome] = OrderedDict()
        self._untracked_run_ids: OrderedDict[str, None] = OrderedDict()

    def prepare(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: LegacyEmit,
    ) -> None:
        """Create eligible Harness state before Runtime starts the timeout clock."""
        if request.mode != _INVESTIGATE_MODE or not request.query.strip():
            return
        with self._lifecycle_lock:
            if context.run_id in self._untracked_run_ids:
                return
            try:
                self._journal.snapshot(context.run_id)
            except RunNotFoundError:
                try:
                    state = self._journal.create(
                        self._kernel.start(
                            run_id=context.run_id,
                            task_kind=TaskKind.INVESTIGATION,
                            objective=Objective(request.query),
                            budget=_SIDECAR_BUDGET,
                        )
                    )
                except RunCapacityError:
                    self._remember_untracked(context.run_id)
                    return
                self._project_events(self._journal.events(context.run_id), state, emit)

    def execute(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: LegacyEmit,
    ) -> Mapping[str, Any]:
        """Delegate a query and project committed Harness events for investigations only."""
        if request.mode != _INVESTIGATE_MODE or not request.query.strip():
            return self._delegate.execute(request, context, emit)
        self.prepare(request, context, emit)
        return self._delegate.execute(request, context, emit)

    def finalize(
        self,
        request: QueryRequest,
        context: RunContext,
        result: QueryResult,
        emit: LegacyEmit,
    ) -> None:
        """Commit Harness state from Runtime's already-authoritative outcome."""
        if request.mode != _INVESTIGATE_MODE or not request.query.strip():
            return
        if (
            result.run_id != context.run_id
            or result.session_id != request.session_id
            or context.snapshot.session_id != request.session_id
        ):
            raise HarnessFinalizationConflictError(
                "Runtime result, request, and context must identify the same run and session"
            )
        with self._lifecycle_lock:
            run_id = context.run_id
            if run_id in self._untracked_run_ids:
                self._untracked_run_ids.pop(run_id, None)
                return
            prior_outcome = self._finalized_outcomes.get(run_id)
            if prior_outcome is not None:
                if prior_outcome is result.outcome:
                    return
                raise HarnessFinalizationConflictError(
                    f"run {run_id} already finalized as {prior_outcome.value}, "
                    f"not {result.outcome.value}"
                )
            try:
                state = self._journal.snapshot(run_id)
            except RunNotFoundError as error:
                raise HarnessFinalizationConflictError(
                    f"run {run_id} was not prepared before finalization"
                ) from error
            self._finalize_created(
                state,
                result,
                emit,
            )

    def _finalize_created(
        self,
        state: AgentRunState,
        result: QueryResult,
        emit: LegacyEmit,
    ) -> None:
        expected_phase = {
            QueryOutcome.SUCCEEDED: RunPhase.COMPLETED,
            QueryOutcome.WAITING_INPUT: RunPhase.WAITING_INPUT,
            QueryOutcome.FAILED: RunPhase.FAILED,
            QueryOutcome.CANCELLED: RunPhase.CANCELLED,
            QueryOutcome.TIMED_OUT: RunPhase.CANCELLED,
        }[result.outcome]
        if state.phase is expected_phase:
            self._remember_outcome(state.run_id, result.outcome)
            return
        if state.phase in {
            RunPhase.COMPLETED,
            RunPhase.WAITING_INPUT,
            RunPhase.FAILED,
            RunPhase.CANCELLED,
        }:
            raise HarnessFinalizationConflictError(
                f"run {state.run_id} is already {state.phase.value}, not {expected_phase.value}"
            )
        if result.outcome in {QueryOutcome.CANCELLED, QueryOutcome.TIMED_OUT}:
            self._commit_cancel(state, emit, result.outcome)
            self._remember_outcome(state.run_id, result.outcome)
            return
        if result.outcome is QueryOutcome.SUCCEEDED:
            if state.phase is RunPhase.ORIENT:
                state = self._commit(
                    state,
                    self._legacy_react.result_for(state, result),
                    emit,
                )
            elif state.phase is not RunPhase.SYNTHESIZE:
                raise HarnessFinalizationConflictError(
                    f"cannot finalize success from {state.phase.value}"
                )
            self._commit_transition(state, RunPhase.COMPLETED, emit)
        elif result.outcome is QueryOutcome.WAITING_INPUT:
            if state.phase is RunPhase.ORIENT:
                state = self._commit(
                    state,
                    self._legacy_react.result_for(state, result),
                    emit,
                )
            elif state.phase is not RunPhase.CLARIFY:
                raise HarnessFinalizationConflictError(
                    f"cannot finalize waiting input from {state.phase.value}"
                )
            self._commit_transition(state, RunPhase.WAITING_INPUT, emit)
        elif result.outcome is QueryOutcome.FAILED:
            if state.phase is not RunPhase.ORIENT:
                raise HarnessFinalizationConflictError(
                    f"cannot finalize failure from {state.phase.value}"
                )
            self._commit(
                state,
                self._legacy_react.result_for(state, result),
                emit,
            )
        self._remember_outcome(state.run_id, result.outcome)

    def _remember_outcome(self, run_id: str, outcome: QueryOutcome) -> None:
        self._finalized_outcomes[run_id] = outcome
        self._finalized_outcomes.move_to_end(run_id)
        while len(self._finalized_outcomes) > _FINALIZATION_CACHE_LIMIT:
            self._finalized_outcomes.popitem(last=False)

    def _remember_untracked(self, run_id: str) -> None:
        # Runtime normally consumes this marker exactly once in finalize(). Bound
        # direct execute-only callers as well so diagnostic fallback cannot leak.
        self._untracked_run_ids[run_id] = None
        self._untracked_run_ids.move_to_end(run_id)
        while len(self._untracked_run_ids) > _FINALIZATION_CACHE_LIMIT:
            self._untracked_run_ids.popitem(last=False)

    def _commit_transition(
        self,
        state: AgentRunState,
        phase: RunPhase,
        emit: LegacyEmit,
    ) -> AgentRunState:
        return self._commit(
            state,
            self._empty_transition(phase),
            emit,
        )

    @staticmethod
    def _empty_transition(phase: RunPhase):
        return NodeResult(StatePatch(), TransitionProposal(phase))

    def _commit_cancel(
        self,
        state: AgentRunState,
        emit: LegacyEmit,
        outcome: QueryOutcome,
    ) -> None:
        reason = "runtime timeout" if outcome is QueryOutcome.TIMED_OUT else "runtime cancellation"
        update = self._kernel.cancel(state, reason=reason)
        committed = self._journal.commit(state.revision, update)
        self._project_events(update.events, committed, emit)

    def _commit(
        self,
        state: AgentRunState,
        result: NodeResult,
        emit: LegacyEmit,
    ) -> AgentRunState:
        update = self._kernel.apply(state, result)
        committed = self._journal.commit(state.revision, update)
        self._project_events(update.events, committed, emit)
        return committed

    @staticmethod
    def _project_events(
        events: tuple[HarnessEvent, ...],
        state: AgentRunState,
        emit: LegacyEmit,
    ) -> None:
        for event in events:
            payload = {
                **event.data,
                "harness_event": event.kind,
                "message": _EVENT_MESSAGES.get(event.kind, f"Harness 事件：{event.kind}"),
                "phase": state.phase.value,
                "level": HarnessQueryExecutor._event_level(event),
                "sequence": event.sequence,
                "state_revision": event.state_revision,
            }
            try:
                emit("agent_trace", payload)
            except Exception:  # noqa: BLE001
                # Sidecar observability must never change the delegated query result.
                _LOG.warning("Failed to emit Harness trace event", exc_info=True)

    @staticmethod
    def _event_level(event: HarnessEvent) -> str:
        if event.kind in {"failure.recorded", "run.failed"}:
            return "error"
        if event.kind in {"interaction.required", "run.cancelled"}:
            return "warning"
        return "info"
