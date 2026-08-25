"""Deterministic adapter from authoritative Runtime results to Harness nodes."""

from __future__ import annotations

from src.runtime.query_runtime import QueryOutcome, QueryResult

from .protocol import (
    Action,
    AgentRunState,
    NodeResult,
    Observation,
    RunFailure,
    RunPhase,
    StatePatch,
    TransitionProposal,
)


_SUMMARY_LIMIT = 240
_ACTION_KIND = "legacy_react"


class LegacyReactNode:
    """Convert one Runtime outcome into a bounded, typed Harness node result."""

    def result_for(self, state: AgentRunState, result: QueryResult) -> NodeResult:
        """Return the next node result without mutating the supplied state."""
        if result.run_id != state.run_id:
            raise ValueError(
                f"Runtime result {result.run_id} does not belong to Harness run {state.run_id}"
            )
        action = Action(
            action_id=self._identifier(state, "action"),
            kind=_ACTION_KIND,
            purpose="Record the authoritative Legacy runtime outcome",
        )

        if result.outcome is QueryOutcome.SUCCEEDED:
            summary = self._summary("Legacy execution succeeded", result.response)
            return self._result(
                action,
                state,
                summary,
                RunPhase.SYNTHESIZE,
            )
        if result.outcome is QueryOutcome.WAITING_INPUT:
            summary = self._summary("Legacy execution requires user input", result.response)
            return self._result(
                action,
                state,
                summary,
                RunPhase.CLARIFY,
            )
        if result.outcome is QueryOutcome.FAILED:
            message = self._error_message(result)
            summary = self._summary("Legacy execution failed", message)
            return self._result(
                action,
                state,
                summary,
                RunPhase.FAILED,
                failure=RunFailure("legacy_error", message),
            )
        raise ValueError(
            "LegacyReactNode only adapts succeeded, waiting_input, and failed outcomes"
        )

    @staticmethod
    def _identifier(state: AgentRunState, kind: str) -> str:
        return f"{state.run_id}:legacy_react:{state.revision}:{kind}"

    def _result(
        self,
        action: Action,
        state: AgentRunState,
        summary: str,
        phase: RunPhase,
        *,
        failure: RunFailure | None = None,
    ) -> NodeResult:
        observation = Observation(
            observation_id=self._identifier(state, "observation"),
            action_id=action.action_id,
            summary=summary,
        )
        return NodeResult(
            patch=StatePatch(
                append_actions=(action,),
                append_observations=(observation,),
                append_failures=() if failure is None else (failure,),
            ),
            transition=TransitionProposal(phase),
            progress="Recorded authoritative Legacy runtime outcome",
        )

    @staticmethod
    def _summary(prefix: str, detail: str) -> str:
        normalized = " ".join(detail.split())
        if not normalized:
            return prefix
        available = _SUMMARY_LIMIT - len(prefix) - 2
        if available <= 0:
            return prefix[:_SUMMARY_LIMIT]
        if len(normalized) > available:
            normalized = f"{normalized[: max(0, available - 3)]}..."
        return f"{prefix}: {normalized}"

    @staticmethod
    def _error_message(result: QueryResult) -> str:
        error = result.error or {}
        message = str(error.get("message") or "").strip()
        if not message:
            message = result.response.strip() or "Legacy runtime reported a failure"
        return LegacyReactNode._summary("", message).lstrip(": ")
