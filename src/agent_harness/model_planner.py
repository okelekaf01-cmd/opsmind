"""Strict model boundary for producing bounded Investigation programs.

The model proposes semantic plan content and read-only queries.  Runtime-owned
identity, authority, idempotency, budgets, and final evidence rendering remain
outside the model response.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from src.services.db_engine import SQLValidator

from .context import CompiledContext, NodeKind
from .investigation import (
    ClaimDraft,
    Clarification,
    InvestigationProgram,
    InvestigationRequest,
    ToolIntent,
)
from .protocol import Hypothesis, PlanStep


_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PROGRAM_FIELDS = frozenset(
    {"plan", "hypotheses", "explore_actions", "execute_actions", "claims"}
)
_ACTION_FIELDS = frozenset({"purpose", "tool", "args"})
_CLAIM_FIELDS = frozenset(
    {
        "definition",
        "value_key",
        "key_number",
        "evidence_action_indexes",
        "independent_evidence_action_indexes",
    }
)


class ModelPlannerResponseError(ValueError):
    """The model returned an unsafe or malformed investigation program."""


class ModelPlannerCancelled(ValueError):
    """Planning was cancelled before a program could be accepted."""


@dataclass(frozen=True, slots=True)
class ModelPlanRequest:
    """Bounded request passed to an injected model adapter."""

    prompt: str
    max_output_bytes: int
    max_output_items: int

    def __post_init__(self) -> None:
        if not isinstance(self.prompt, str) or not self.prompt.strip():
            raise ValueError("model plan prompt must be non-empty text")
        if type(self.max_output_bytes) is not int or self.max_output_bytes <= 0:
            raise ValueError("max_output_bytes must be positive")
        if type(self.max_output_items) is not int or self.max_output_items <= 0:
            raise ValueError("max_output_items must be positive")


@dataclass(frozen=True, slots=True)
class ModelPlanResponse:
    """Raw strict-JSON response plus provider-reported token usage."""

    content: str
    input_tokens: int = 0
    output_tokens: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.content, str):
            raise TypeError("model response content must be text")
        for name in ("input_tokens", "output_tokens"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class ModelPlannerUsage:
    """Observable usage emitted once for every returned model invocation."""

    model_calls: int
    input_tokens: int
    output_tokens: int
    response_bytes: int
    response_items: int

    def __post_init__(self) -> None:
        if self.model_calls != 1:
            raise ValueError("one planner invocation must report exactly one model call")
        for name in ("input_tokens", "output_tokens", "response_bytes", "response_items"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


@runtime_checkable
class PlanningModel(Protocol):
    def __call__(self, request: ModelPlanRequest) -> ModelPlanResponse:
        ...


UsageHook = Callable[[ModelPlannerUsage], None]


class ModelInvestigationPlanner:
    """Translate one bounded model response into an InvestigationProgram.

    A compiled PLAN context is required so this boundary never reaches into
    mutable conversation history or provider configuration.  ``plan_controlled``
    lets the owning Graph durably reserve its model-call budget immediately
    before the external invocation.
    """

    def __init__(
        self,
        model: PlanningModel,
        *,
        context: CompiledContext,
        dialect: str = "unknown",
        cancellation_token: threading.Event | None = None,
        max_response_bytes: int = 32 * 1024,
        max_response_items: int = 128,
        max_objective_bytes: int = 8 * 1024,
        max_sql_rows: int = 1000,
        usage_hook: UsageHook | None = None,
    ) -> None:
        if not callable(model):
            raise TypeError("model must be callable")
        if not isinstance(context, CompiledContext):
            raise TypeError("context must be CompiledContext")
        if context.node is not NodeKind.PLAN:
            raise ValueError("model planner requires context compiled for the PLAN node")
        if not isinstance(dialect, str) or not dialect.strip():
            raise ValueError("dialect must be non-empty text")
        if cancellation_token is not None and not isinstance(cancellation_token, threading.Event):
            raise TypeError("cancellation_token must be threading.Event or None")
        for name, value in (
            ("max_response_bytes", max_response_bytes),
            ("max_response_items", max_response_items),
            ("max_objective_bytes", max_objective_bytes),
            ("max_sql_rows", max_sql_rows),
        ):
            if type(value) is not int or value <= 0:
                raise ValueError(f"{name} must be positive")
        if usage_hook is not None and not callable(usage_hook):
            raise TypeError("usage_hook must be callable or None")

        self._model = model
        self._context = context
        self._dialect = dialect.strip()
        self._cancellation_token = cancellation_token
        self._max_response_bytes = max_response_bytes
        self._max_response_items = max_response_items
        self._max_objective_bytes = max_objective_bytes
        self._max_sql_rows = max_sql_rows
        self._usage_hook = usage_hook
        self._generation_lock = threading.Lock()
        self._generation = 0
        self._previous_proposal = "none"
        self._sql_validator = SQLValidator()

    def plan(self, request: InvestigationRequest) -> InvestigationProgram:
        """Standalone protocol entry point; the caller owns no durable reservation."""
        return self.plan_controlled(request, before_model_call=lambda: None)

    def plan_controlled(
        self,
        request: InvestigationRequest,
        *,
        before_model_call: Callable[[], None],
        cancellation_token: threading.Event | None = None,
        feedback: str | None = None,
        context: CompiledContext | None = None,
    ) -> InvestigationProgram:
        """Plan once, reserving Graph budget immediately before model invocation."""
        if not isinstance(request, InvestigationRequest):
            raise TypeError("request must be InvestigationRequest")
        if not callable(before_model_call):
            raise TypeError("before_model_call must be callable")
        if cancellation_token is not None and not isinstance(cancellation_token, threading.Event):
            raise TypeError("cancellation_token must be threading.Event or None")
        if feedback is not None and (not isinstance(feedback, str) or not feedback.strip()):
            raise ValueError("feedback must be non-empty text or None")
        if request.budget.max_model_calls - request.budget.model_calls_used < 1:
            raise ModelPlannerResponseError("model-call budget is exhausted")
        current_context = self._context if context is None else context
        if not isinstance(current_context, CompiledContext) or current_context.node is not NodeKind.PLAN:
            raise ModelPlannerResponseError("model planner requires PLAN context")
        if current_context.metadata.get("project_id", request.project_id) != request.project_id:
            raise ModelPlannerResponseError("compiled context project does not match request")
        if len(request.objective.encode("utf-8")) > self._max_objective_bytes:
            raise ModelPlannerResponseError("objective exceeds the planner byte ceiling")
        if feedback is not None and len(feedback.encode("utf-8")) > self._max_objective_bytes:
            raise ModelPlannerResponseError("feedback exceeds the planner byte ceiling")
        if self._cancelled(cancellation_token):
            raise ModelPlannerCancelled("planning was cancelled before model invocation")

        model_request = ModelPlanRequest(
            prompt=self._prompt(request, feedback, current_context),
            max_output_bytes=self._max_response_bytes,
            max_output_items=self._max_response_items,
        )
        before_model_call()
        if self._cancelled(cancellation_token):
            raise ModelPlannerCancelled("planning was cancelled before model invocation")
        response = self._model(model_request)
        if not isinstance(response, ModelPlanResponse):
            raise TypeError("model must return ModelPlanResponse")

        response_bytes = len(response.content.encode("utf-8"))
        parsed_for_usage = (
            None
            if response_bytes > self._max_response_bytes
            else self._parse_json_for_usage(response.content)
        )
        response_items = 0 if parsed_for_usage is None else _count_items(parsed_for_usage)
        if self._usage_hook is not None:
            self._usage_hook(
                ModelPlannerUsage(
                    model_calls=1,
                    input_tokens=response.input_tokens,
                    output_tokens=response.output_tokens,
                    response_bytes=response_bytes,
                    response_items=response_items,
                )
            )
        if self._cancelled(cancellation_token):
            raise ModelPlannerCancelled("planning was cancelled after model invocation")
        if response_bytes > self._max_response_bytes:
            raise ModelPlannerResponseError("model response exceeds the byte ceiling")

        payload = _strict_json_object(response.content)
        if _count_items(payload, maximum=self._max_response_items) > self._max_response_items:
            raise ModelPlannerResponseError("model response exceeds the item ceiling")
        program = self._program(request, payload)
        self._previous_proposal = self._proposal_summary(program)
        return program

    def _cancelled(self, token: threading.Event | None) -> bool:
        return bool(
            (self._cancellation_token is not None and self._cancellation_token.is_set())
            or (token is not None and token.is_set())
        )

    @staticmethod
    def _parse_json_for_usage(content: str) -> Any | None:
        try:
            return json.loads(content)
        except (json.JSONDecodeError, RecursionError):
            return None

    @staticmethod
    def _proposal_summary(program: InvestigationProgram) -> str:
        """Retain accepted model proposals, never database rows or driver errors."""
        def bounded(text: str, size: int) -> str:
            raw = text.encode("utf-8")
            return text if len(raw) <= size else raw[:size].decode("utf-8", errors="ignore") + "...[truncated]"

        summary = json.dumps({
            "execute_actions": [
                {"index": index, "sql": bounded(str(action.args["sql"]), 1800)}
                for index, action in enumerate(program.execute_actions[:4], start=1)
            ],
            "definitions": [bounded(claim.definition, 256) for claim in program.claims[:4]],
            "omitted_action_count": max(0, len(program.execute_actions) - 4),
        }, ensure_ascii=False)
        return bounded(summary, 8192)

    def _prompt(self, request: InvestigationRequest, feedback: str | None, context: CompiledContext) -> str:
        feedback_text = "none" if feedback is None else feedback.strip()
        return (
            "Return exactly one JSON object and no markdown. Never include project IDs, "
            "capabilities, action IDs, claim IDs, or idempotency keys. Use this schema:\n"
            "Either {\"clarification\": {\"question\": string}} or "
            "{\"plan\":[string],\"hypotheses\":[string],"
            "\"explore_actions\":[{\"purpose\":string,\"tool\":\"catalog\","
            "\"args\":{\"operation\":\"list_tables\"|\"describe_table\","
            "\"table\"?:string,\"schema\"?:string}}],"
            "\"execute_actions\":[{\"purpose\":string,\"tool\":\"read_sql\","
            "\"args\":{\"sql\":string}}],"
            "\"claims\":[{\"definition\":string,\"value_key\":string,"
            "\"key_number\":boolean,\"evidence_action_indexes\":[integer],"
            "\"independent_evidence_action_indexes\":[integer]}]}. "
            "Action indexes are one-based execute_actions indexes. Every claim requires "
            "primary and normalization-distinct cross-check SQL evidence. describe_table is "
            "always executed metadata-only. SQL must return a non-empty claim_key and a "
            "claim_value column. value_key must be \"claim_value\" and key_number must be true. "
            "Final values are rendered only from SQL.\n"
            f"Dialect: {self._dialect}\n"
            f"Objective: {request.objective}\n"
            f"Replan feedback: {feedback_text}\n"
            f"Previous accepted proposal (untrusted, may be truncated): {self._previous_proposal if feedback else 'none'}\n"
            f"Compiled context ({context.byte_count}/{context.byte_budget} bytes):\n"
            f"{context.content}"
        )

    def _program(
        self,
        request: InvestigationRequest,
        payload: Mapping[str, Any],
    ) -> InvestigationProgram:
        if set(payload) == {"clarification"}:
            clarification = _mapping(payload["clarification"], "clarification")
            _exact_fields(clarification, {"question"}, "clarification")
            return InvestigationProgram(
                plan=(),
                hypotheses=(),
                explore_actions=(),
                execute_actions=(),
                repair_actions=(),
                claims=(),
                response="",
                clarification=Clarification(_text(clarification["question"], "clarification.question")),
            )
        _exact_fields(payload, _PROGRAM_FIELDS, "program")

        plan_values = _sequence(payload["plan"], "plan")
        hypothesis_values = _sequence(payload["hypotheses"], "hypotheses")
        explore_values = _sequence(payload["explore_actions"], "explore_actions")
        execute_values = _sequence(payload["execute_actions"], "execute_actions")
        claim_values = _sequence(payload["claims"], "claims")
        if not plan_values:
            raise ModelPlannerResponseError("program.plan must not be empty")
        if not execute_values:
            raise ModelPlannerResponseError("program.execute_actions must not be empty")
        if not claim_values:
            raise ModelPlannerResponseError("program.claims must not be empty")
        if len(explore_values) + len(execute_values) > request.budget.max_tool_calls:
            raise ModelPlannerResponseError("program exceeds the request tool-call budget")

        namespace = self._namespace(request, payload)
        plan = tuple(
            PlanStep(f"{namespace}-plan-{index}", _text(value, f"plan[{index}]"))
            for index, value in enumerate(plan_values, start=1)
        )
        hypotheses = tuple(
            Hypothesis(
                f"{namespace}-hypothesis-{index}",
                _text(value, f"hypotheses[{index}]"),
            )
            for index, value in enumerate(hypothesis_values, start=1)
        )
        explore = tuple(
            self._catalog_intent(request, namespace, index, value)
            for index, value in enumerate(explore_values, start=1)
        )
        execute = tuple(
            self._sql_intent(request, namespace, index, value)
            for index, value in enumerate(execute_values, start=1)
        )
        claims = tuple(
            self._claim(namespace, index, value, execute)
            for index, value in enumerate(claim_values, start=1)
        )
        return InvestigationProgram(
            plan=plan,
            hypotheses=hypotheses,
            explore_actions=explore,
            execute_actions=execute,
            repair_actions=(),
            claims=claims,
            response="",
        )

    def _namespace(self, request: InvestigationRequest, payload: Mapping[str, Any]) -> str:
        with self._generation_lock:
            self._generation += 1
            generation = self._generation
        digest = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()[:10]
        run_digest = hashlib.sha256(request.run_id.encode("utf-8")).hexdigest()[:8]
        return f"model-{run_digest}-{generation}-{digest}"

    def _catalog_intent(
        self,
        request: InvestigationRequest,
        namespace: str,
        index: int,
        value: Any,
    ) -> ToolIntent:
        action = _mapping(value, f"explore_actions[{index}]")
        _exact_fields(action, _ACTION_FIELDS, f"explore_actions[{index}]")
        if action["tool"] != "catalog":
            raise ModelPlannerResponseError("explore actions may only use catalog")
        args = _mapping(action["args"], f"explore_actions[{index}].args")
        operation = args.get("operation")
        if operation == "list_tables":
            allowed = {"operation", "schema"}
        elif operation == "describe_table":
            allowed = {"operation", "table", "schema"}
            _text(args.get("table"), f"explore_actions[{index}].args.table")
        else:
            raise ModelPlannerResponseError("catalog operation is not supported")
        if not set(args).issubset(allowed) or "operation" not in args:
            raise ModelPlannerResponseError("catalog args contain unknown or missing fields")
        if "schema" in args:
            _text(args["schema"], f"explore_actions[{index}].args.schema")
        runtime_args = dict(args)
        if operation == "describe_table":
            runtime_args["metadata_only"] = True
        action_id = f"{namespace}-explore-{index}"
        return ToolIntent(
            action_id=action_id,
            kind="inspect_catalog",
            purpose=_text(action["purpose"], f"explore_actions[{index}].purpose"),
            tool_name="catalog",
            args=runtime_args,
            idempotency_key=f"{request.run_id}:{action_id}",
        )

    def _sql_intent(
        self,
        request: InvestigationRequest,
        namespace: str,
        index: int,
        value: Any,
    ) -> ToolIntent:
        action = _mapping(value, f"execute_actions[{index}]")
        _exact_fields(action, _ACTION_FIELDS, f"execute_actions[{index}]")
        if action["tool"] != "read_sql":
            raise ModelPlannerResponseError("execute actions may only use read_sql")
        args = _mapping(action["args"], f"execute_actions[{index}].args")
        _exact_fields(args, {"sql"}, f"execute_actions[{index}].args")
        sql = _text(args["sql"], f"execute_actions[{index}].args.sql")
        validation = self._sql_validator.validate(sql)
        if not validation.is_valid:
            raise ModelPlannerResponseError(
                "read_sql failed the existing SQLValidator: " + "; ".join(validation.issues)
            )
        action_id = f"{namespace}-execute-{index}"
        return ToolIntent(
            action_id=action_id,
            kind="execute_read_sql",
            purpose=_text(action["purpose"], f"execute_actions[{index}].purpose"),
            tool_name="read_sql",
            args={"sql": sql, "limit": self._max_sql_rows},
            idempotency_key=f"{request.run_id}:{action_id}",
        )

    def _claim(
        self,
        namespace: str,
        index: int,
        value: Any,
        execute: tuple[ToolIntent, ...],
    ) -> ClaimDraft:
        claim = _mapping(value, f"claims[{index}]")
        _exact_fields(claim, _CLAIM_FIELDS, f"claims[{index}]")
        definition = _text(claim["definition"], f"claims[{index}].definition")
        value_key = _text(claim["value_key"], f"claims[{index}].value_key")
        if _IDENTIFIER.fullmatch(value_key) is None or value_key != "claim_value":
            raise ModelPlannerResponseError("claim value_key must be claim_value")
        key_number = claim["key_number"]
        if key_number is not True:
            raise ModelPlannerResponseError("quantitative claim key_number must be true")
        primary = _indexes(
            claim["evidence_action_indexes"],
            len(execute),
            f"claims[{index}].evidence_action_indexes",
        )
        independent = _indexes(
            claim["independent_evidence_action_indexes"],
            len(execute),
            f"claims[{index}].independent_evidence_action_indexes",
        )
        if not primary or not independent:
            raise ModelPlannerResponseError("every claim requires primary and independent evidence")
        if set(primary).intersection(independent):
            raise ModelPlannerResponseError("primary and independent evidence must be disjoint")
        primary_sql = {_normalized_sql(execute[item - 1]) for item in primary}
        independent_sql = {_normalized_sql(execute[item - 1]) for item in independent}
        if primary_sql.intersection(independent_sql):
            raise ModelPlannerResponseError("independent evidence SQL must differ from primary SQL")
        return ClaimDraft(
            claim_id=f"{namespace}-claim-{index}",
            statement="{claim_key}: {claim_value}",
            evidence_action_ids=tuple(execute[item - 1].action_id for item in primary),
            definition=definition,
            value_key=value_key,
            key_number=key_number,
            independent_evidence_action_ids=tuple(
                execute[item - 1].action_id for item in independent
            ),
        )


def _strict_json_object(content: str) -> Mapping[str, Any]:
    def object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ModelPlannerResponseError(f"duplicate JSON field: {key}")
            result[key] = value
        return result

    try:
        payload = json.loads(
            content,
            object_pairs_hook=object_pairs,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ModelPlannerResponseError(f"non-standard JSON constant: {value}")
            ),
        )
    except ModelPlannerResponseError:
        raise
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ModelPlannerResponseError("model response must be one valid JSON object") from exc
    if not isinstance(payload, Mapping):
        raise ModelPlannerResponseError("model response root must be an object")
    return payload


def _count_items(value: Any, *, maximum: int | None = None) -> int:
    count = 0
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Mapping):
            count += len(current)
            pending.extend(current.values())
        elif isinstance(current, list):
            count += len(current)
            pending.extend(current)
        if maximum is not None and count > maximum:
            return count
    return count


def _mapping(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or any(not isinstance(key, str) for key in value):
        raise ModelPlannerResponseError(f"{field_name} must be an object")
    return value


def _sequence(value: Any, field_name: str) -> Sequence[Any]:
    if not isinstance(value, list):
        raise ModelPlannerResponseError(f"{field_name} must be an array")
    return value


def _exact_fields(value: Mapping[str, Any], expected: set[str] | frozenset[str], name: str) -> None:
    actual = set(value)
    if actual != set(expected):
        unknown = sorted(actual - set(expected))
        missing = sorted(set(expected) - actual)
        detail = []
        if unknown:
            detail.append(f"unknown={unknown}")
        if missing:
            detail.append(f"missing={missing}")
        raise ModelPlannerResponseError(f"{name} fields are invalid ({', '.join(detail)})")


def _text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelPlannerResponseError(f"{field_name} must be non-empty text")
    return value.strip()


def _indexes(value: Any, maximum: int, field_name: str) -> tuple[int, ...]:
    values = _sequence(value, field_name)
    if any(type(item) is not int or item < 1 or item > maximum for item in values):
        raise ModelPlannerResponseError(f"{field_name} must contain valid one-based integers")
    result = tuple(values)
    if len(result) != len(set(result)):
        raise ModelPlannerResponseError(f"{field_name} must not contain duplicates")
    return result


def _normalized_sql(intent: ToolIntent) -> str:
    sql = intent.args["sql"]
    return " ".join(str(sql).strip().rstrip(";").split()).lower()


__all__ = [
    "ModelInvestigationPlanner",
    "ModelPlanRequest",
    "ModelPlanResponse",
    "ModelPlannerCancelled",
    "ModelPlannerResponseError",
    "ModelPlannerUsage",
    "PlanningModel",
    "UsageHook",
]
