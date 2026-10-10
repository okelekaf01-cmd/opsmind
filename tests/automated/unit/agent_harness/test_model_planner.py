from __future__ import annotations

import json
import threading
from dataclasses import replace
from typing import Callable

import pytest

from src.agent_harness.context import CompiledContext, NodeKind
from src.agent_harness.investigation import InvestigationRequest
from src.agent_harness.model_planner import (
    ModelInvestigationPlanner,
    ModelPlanRequest,
    ModelPlanResponse,
    ModelPlannerCancelled,
    ModelPlannerResponseError,
    ModelPlannerUsage,
)
from src.agent_harness.protocol import BudgetLedger


class ScriptedModel:
    def __init__(
        self,
        content: str,
        *,
        on_call: Callable[[], None] | None = None,
    ) -> None:
        self.content = content
        self.on_call = on_call
        self.calls: list[ModelPlanRequest] = []

    def __call__(self, request: ModelPlanRequest) -> ModelPlanResponse:
        self.calls.append(request)
        if self.on_call is not None:
            self.on_call()
        return ModelPlanResponse(self.content, input_tokens=23, output_tokens=17)


def _context(*, project_id: str = "project-1") -> CompiledContext:
    content = "[project:catalog]\norders(order_id, amount)"
    return CompiledContext(
        snapshot_id="snapshot-1",
        node=NodeKind.PLAN,
        token_budget=64,
        token_estimate=(len(content) + 3) // 4,
        content=content,
        manifest=(),
        omitted=(),
        metadata={"project_id": project_id},
        byte_budget=256,
        byte_count=len(content.encode("utf-8")),
    )


def _request(*, max_model_calls: int = 2, max_tool_calls: int = 4) -> InvestigationRequest:
    return InvestigationRequest(
        run_id="run-1",
        project_id="project-1",
        objective="Calculate total sales with an independent cross-check.",
        budget=BudgetLedger(
            max_steps=20,
            max_model_calls=max_model_calls,
            max_tool_calls=max_tool_calls,
        ),
    )


def _program_payload() -> dict[str, object]:
    return {
        "plan": ["Inspect the catalog", "Calculate and cross-check total sales"],
        "hypotheses": ["The two aggregations should agree"],
        "explore_actions": [
            {
                "purpose": "List the available tables",
                "tool": "catalog",
                "args": {"operation": "list_tables"},
            }
        ],
        "execute_actions": [
            {
                "purpose": "Calculate total sales",
                "tool": "read_sql",
                "args": {
                    "sql": (
                        "SELECT 'total_sales' AS claim_key, "
                        "SUM(amount) AS claim_value FROM sales"
                    )
                },
            },
            {
                "purpose": "Cross-check total sales independently",
                "tool": "read_sql",
                "args": {
                    "sql": (
                        "SELECT 'total_sales' AS claim_key, "
                        "(SELECT SUM(amount) FROM sales) AS claim_value"
                    )
                },
            },
        ],
        "claims": [
            {
                "definition": "Total sales is the sum of recorded sale amounts.",
                "value_key": "claim_value",
                "key_number": True,
                "evidence_action_indexes": [1],
                "independent_evidence_action_indexes": [2],
            }
        ],
    }


def _json(value: object) -> str:
    return json.dumps(value, separators=(",", ":"))


def test_planner_builds_only_runtime_owned_ids_and_reports_model_usage() -> None:
    model = ScriptedModel(_json(_program_payload()))
    reservations: list[str] = []
    usage: list[ModelPlannerUsage] = []
    planner = ModelInvestigationPlanner(
        model,
        context=_context(),
        dialect="duckdb",
        max_response_bytes=8192,
        max_response_items=128,
        usage_hook=usage.append,
    )

    first = planner.plan_controlled(
        _request(),
        before_model_call=lambda: reservations.append("reserved"),
    )
    second = planner.plan(_request())

    assert reservations == ["reserved"]
    assert len(model.calls) == 2
    assert model.calls[0].max_output_bytes == 8192
    assert model.calls[0].max_output_items == 128
    assert "Dialect: duckdb" in model.calls[0].prompt
    assert "orders(order_id, amount)" in model.calls[0].prompt
    assert usage[0].model_calls == 1
    assert (usage[0].input_tokens, usage[0].output_tokens) == (23, 17)
    assert first.response == ""
    assert first.claims[0].statement == "{claim_key}: {claim_value}"
    assert first.execute_actions[0].args["limit"] == 1000
    assert all(action.idempotency_key.startswith("run-1:model-") for action in (
        first.explore_actions + first.execute_actions
    ))
    assert {action.action_id for action in first.explore_actions + first.execute_actions}.isdisjoint(
        {action.action_id for action in second.explore_actions + second.execute_actions}
    )


def test_planner_accepts_an_exact_clarification_without_calling_tools() -> None:
    model = ScriptedModel(_json({"clarification": {"question": "Which date defines March?"}}))
    planner = ModelInvestigationPlanner(model, context=_context())

    program = planner.plan(_request())

    assert program.clarification is not None
    assert program.clarification.question == "Which date defines March?"
    assert program.execute_actions == ()
    assert program.response == ""


def test_planner_forces_catalog_description_to_metadata_only() -> None:
    payload = _program_payload()
    payload["explore_actions"][0]["args"] = {  # type: ignore[index]
        "operation": "describe_table",
        "table": "sales",
    }
    planner = ModelInvestigationPlanner(
        ScriptedModel(_json(payload)),
        context=_context(),
    )

    program = planner.plan(_request())

    assert program.explore_actions[0].args == {
        "operation": "describe_table",
        "table": "sales",
        "metadata_only": True,
    }


@pytest.mark.parametrize(
    "mutate, message",
    [
        (
            lambda value: value.update({"project_id": "model-chosen-project"}),
            "program fields are invalid",
        ),
        (
            lambda value: value["execute_actions"][0].update({"tool": "sandbox"}),
            "execute actions may only use read_sql",
        ),
        (
            lambda value: value["execute_actions"][0].update(
                {"args": {"sql": "DELETE FROM sales"}}
            ),
            "failed the existing SQLValidator",
        ),
        (
            lambda value: value["claims"][0].update(
                {"independent_evidence_action_indexes": []}
            ),
            "requires primary and independent evidence",
        ),
        (
            lambda value: value["claims"][0].update({"value_key": "other_value"}),
            "value_key must be claim_value",
        ),
        (
            lambda value: value["claims"][0].update({"key_number": False}),
            "key_number must be true",
        ),
    ],
)
def test_planner_rejects_unowned_fields_unsupported_tools_and_unverified_claims(
    mutate: Callable[[dict[str, object]], None],
    message: str,
) -> None:
    payload = _program_payload()
    mutate(payload)
    planner = ModelInvestigationPlanner(ScriptedModel(_json(payload)), context=_context())

    with pytest.raises(ModelPlannerResponseError, match=message):
        planner.plan(_request())


def test_planner_rejects_a_normalized_duplicate_as_independent_evidence() -> None:
    payload = _program_payload()
    primary = payload["execute_actions"][0]["args"]["sql"]  # type: ignore[index]
    payload["execute_actions"][1]["args"]["sql"] = f"  {primary};  "  # type: ignore[index]
    planner = ModelInvestigationPlanner(ScriptedModel(_json(payload)), context=_context())

    with pytest.raises(ModelPlannerResponseError, match="independent evidence SQL must differ"):
        planner.plan(_request())


def test_planner_enforces_response_byte_and_item_ceilings_after_charging_usage() -> None:
    content = _json({"clarification": {"question": "Need a date"}})
    byte_usage: list[ModelPlannerUsage] = []
    byte_planner = ModelInvestigationPlanner(
        ScriptedModel(content),
        context=_context(),
        max_response_bytes=len(content.encode("utf-8")) - 1,
        usage_hook=byte_usage.append,
    )
    item_planner = ModelInvestigationPlanner(
        ScriptedModel(content),
        context=_context(),
        max_response_items=1,
    )

    with pytest.raises(ModelPlannerResponseError, match="byte ceiling"):
        byte_planner.plan(_request())
    with pytest.raises(ModelPlannerResponseError, match="item ceiling"):
        item_planner.plan(_request())

    assert byte_usage[0].response_bytes == len(content.encode("utf-8"))


def test_planner_rejects_cancellation_before_and_after_the_model_boundary() -> None:
    before = threading.Event()
    before.set()
    never_called = ScriptedModel(_json(_program_payload()))
    early = ModelInvestigationPlanner(never_called, context=_context(), cancellation_token=before)

    with pytest.raises(ModelPlannerCancelled, match="before model invocation"):
        early.plan(_request())
    assert never_called.calls == []

    after = threading.Event()
    called = ScriptedModel(_json(_program_payload()), on_call=after.set)
    late = ModelInvestigationPlanner(called, context=_context())

    with pytest.raises(ModelPlannerCancelled, match="after model invocation"):
        late.plan_controlled(
            _request(),
            before_model_call=lambda: None,
            cancellation_token=after,
        )
    assert len(called.calls) == 1


def test_planner_rejects_exhausted_model_budget_or_wrong_project_before_call() -> None:
    model = ScriptedModel(_json(_program_payload()))

    with pytest.raises(ModelPlannerResponseError, match="budget is exhausted"):
        ModelInvestigationPlanner(model, context=_context()).plan(
            _request(max_model_calls=0)
        )
    with pytest.raises(ModelPlannerResponseError, match="project does not match"):
        ModelInvestigationPlanner(model, context=_context(project_id="other-project")).plan(
            _request()
        )

    assert model.calls == []


def test_planner_rejects_duplicate_json_fields_and_insufficient_tool_budget() -> None:
    duplicate = '{"clarification":{"question":"one","question":"two"}}'
    duplicate_planner = ModelInvestigationPlanner(ScriptedModel(duplicate), context=_context())
    budget_planner = ModelInvestigationPlanner(
        ScriptedModel(_json(_program_payload())),
        context=_context(),
    )

    with pytest.raises(ModelPlannerResponseError, match="duplicate JSON field"):
        duplicate_planner.plan(_request())
    with pytest.raises(ModelPlannerResponseError, match="tool-call budget"):
        budget_planner.plan(_request(max_tool_calls=2))
