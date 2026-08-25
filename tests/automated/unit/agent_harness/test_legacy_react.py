from __future__ import annotations

from types import MappingProxyType

import pytest

from src.agent_harness import (
    BudgetLedger,
    HarnessKernel,
    LegacyReactNode,
    Objective,
    RunFailure,
    RunPhase,
    TaskKind,
)
from src.runtime import QueryOutcome, QueryResult


def _state(run_id: str = "legacy-run"):
    return HarnessKernel().start(
        run_id=run_id,
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("inspect revenue"),
        budget=BudgetLedger(max_steps=3, max_model_calls=0, max_tool_calls=0),
    ).state


def _result(
    outcome: QueryOutcome,
    *,
    run_id: str = "legacy-run",
    response: str = "answer",
    error: str | None = None,
) -> QueryResult:
    return QueryResult(
        run_id=run_id,
        session_id="session-1",
        outcome=outcome,
        response=response,
        intent=None,
        response_blocks=(),
        artifacts=(),
        evidence_id=None,
        error=None if error is None else MappingProxyType({"message": error}),
        legacy_payload=MappingProxyType({"response": response, "large": "payload"}),
    )


@pytest.mark.parametrize(
    ("outcome", "phase", "has_failure"),
    [
        (QueryOutcome.SUCCEEDED, RunPhase.SYNTHESIZE, False),
        (QueryOutcome.WAITING_INPUT, RunPhase.CLARIFY, False),
        (QueryOutcome.FAILED, RunPhase.FAILED, True),
    ],
)
def test_legacy_react_returns_typed_deterministic_results(
    outcome: QueryOutcome,
    phase: RunPhase,
    has_failure: bool,
) -> None:
    state = _state()
    node = LegacyReactNode()

    first = node.result_for(state, _result(outcome, error="database unavailable"))
    second = node.result_for(state, _result(outcome, error="database unavailable"))

    assert first == second
    assert first.transition.phase is phase
    action = first.patch.append_actions[0]
    observation = first.patch.append_observations[0]
    assert action.action_id == "legacy-run:legacy_react:0:action"
    assert observation.observation_id == "legacy-run:legacy_react:0:observation"
    assert observation.action_id == action.action_id
    assert bool(first.patch.append_failures) is has_failure
    if has_failure:
        assert first.patch.append_failures == (RunFailure("legacy_error", "database unavailable"),)


def test_legacy_react_binds_long_legacy_output_without_copying_payload() -> None:
    long_response = "x" * 1000
    result = LegacyReactNode().result_for(
        _state(),
        _result(QueryOutcome.SUCCEEDED, response=long_response),
    )

    observation = result.patch.append_observations[0]
    assert len(observation.summary) <= 240
    assert observation.summary != long_response
    assert result.patch.append_actions[0].purpose == "Record the authoritative Legacy runtime outcome"


def test_legacy_react_rejects_a_result_from_another_run() -> None:
    with pytest.raises(ValueError, match="does not belong"):
        LegacyReactNode().result_for(
            _state("expected-run"),
            _result(QueryOutcome.SUCCEEDED, run_id="other-run"),
        )


@pytest.mark.parametrize("outcome", [QueryOutcome.CANCELLED, QueryOutcome.TIMED_OUT])
def test_legacy_react_rejects_cancelled_and_timed_out_results(outcome: QueryOutcome) -> None:
    with pytest.raises(ValueError, match="only adapts"):
        LegacyReactNode().result_for(_state(), _result(outcome))
