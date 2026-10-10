"""Deterministic Investigation Graph built on the Agent Harness protocol.

The graph owns control flow, budgets, verification, and durable state updates.
All effectful catalog and SQL work is delegated to ``ToolGateway``.
"""

from __future__ import annotations

import inspect
import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import Enum
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from .context import ContextSnapshot
from .journal import InMemoryRunJournal
from .kernel import HarnessKernel
from .persistence import RunVersionManifest, SQLiteRunStore
from .protocol import (
    Action,
    AgentRunState,
    BudgetLedger,
    Claim,
    Hypothesis,
    InteractionInput,
    NodeResult,
    Objective,
    Observation,
    PlanStep,
    RunFailure,
    RunPhase,
    StatePatch,
    StopReason,
    TaskKind,
    TransitionProposal,
)
from .tools import (
    CapabilityGrant,
    ToolGateway,
    ToolObservation,
    ToolRequest,
    ToolStatus,
)
from .verification import (
    BoundedVerificationLoop,
    ClaimCandidate,
    EvidencePresenceVerifier,
    EvidenceRef,
    RiskLevel,
    SQLResultVerifier,
    VerificationDecision,
    VerificationReport,
    VerificationContext,
    VerifierRegistry,
)


class InvestigationOutcome(str, Enum):
    SUCCEEDED = "succeeded"
    WAITING_INPUT = "waiting_input"
    CANCELLED = "cancelled"
    FAILED = "failed"


class UnsupportedInvestigationError(ValueError):
    """The deterministic planner cannot safely interpret the objective."""


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be non-empty text")
    return value


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


def _require_tuple(value: object, item_type: type, field_name: str) -> None:
    if type(value) is not tuple or any(not isinstance(item, item_type) for item in value):
        raise TypeError(f"{field_name} must be a tuple of {item_type.__name__}")


@dataclass(frozen=True, slots=True)
class InvestigationRequest:
    run_id: str
    project_id: str
    objective: str
    budget: BudgetLedger

    def __post_init__(self) -> None:
        _require_text(self.run_id, "request.run_id")
        _require_text(self.project_id, "request.project_id")
        _require_text(self.objective, "request.objective")
        if not isinstance(self.budget, BudgetLedger):
            raise TypeError("request.budget must be BudgetLedger")
        if any(
            (
                self.budget.steps_used,
                self.budget.model_calls_used,
                self.budget.tool_calls_used,
            )
        ):
            raise ValueError("an investigation must start with an unused budget")


@dataclass(frozen=True, slots=True)
class ToolIntent:
    action_id: str
    kind: str
    purpose: str
    tool_name: str
    args: Mapping[str, Any]
    idempotency_key: str

    def __post_init__(self) -> None:
        for name in ("action_id", "kind", "purpose", "tool_name", "idempotency_key"):
            _require_text(getattr(self, name), f"tool_intent.{name}")
        if not isinstance(self.args, Mapping):
            raise TypeError("tool_intent.args must be a mapping")
        object.__setattr__(self, "args", _freeze(self.args))

    def action(self) -> Action:
        return Action(self.action_id, self.kind, self.purpose)


@dataclass(frozen=True, slots=True)
class ClaimDraft:
    claim_id: str
    statement: str
    evidence_action_ids: tuple[str, ...]
    definition: str = "Value returned by the verified read-only SQL investigation."
    value_key: str = "claim_value"
    key_number: bool = False
    independent_evidence_action_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.claim_id, "claim_draft.claim_id")
        _require_text(self.statement, "claim_draft.statement")
        _require_text(self.definition, "claim_draft.definition")
        _require_text(self.value_key, "claim_draft.value_key")
        for values, name in (
            (self.evidence_action_ids, "evidence_action_ids"),
            (self.independent_evidence_action_ids, "independent_evidence_action_ids"),
        ):
            if type(values) is not tuple or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise TypeError(f"claim_draft.{name} must be a tuple of non-empty strings")
            if len(values) != len(set(values)):
                raise ValueError(f"claim_draft.{name} must not contain duplicates")
        if not self.evidence_action_ids:
            raise ValueError("claim_draft.evidence_action_ids must not be empty")
        if type(self.key_number) is not bool:
            raise TypeError("claim_draft.key_number must be bool")


@dataclass(frozen=True, slots=True)
class Clarification:
    question: str

    def __post_init__(self) -> None:
        _require_text(self.question, "clarification.question")


@dataclass(frozen=True, slots=True)
class InvestigationProgram:
    plan: tuple[PlanStep, ...]
    hypotheses: tuple[Hypothesis, ...]
    explore_actions: tuple[ToolIntent, ...]
    execute_actions: tuple[ToolIntent, ...]
    repair_actions: tuple[ToolIntent, ...]
    claims: tuple[ClaimDraft, ...]
    response: str
    clarification: Clarification | None = None

    def __post_init__(self) -> None:
        _require_tuple(self.plan, PlanStep, "program.plan")
        _require_tuple(self.hypotheses, Hypothesis, "program.hypotheses")
        _require_tuple(self.explore_actions, ToolIntent, "program.explore_actions")
        _require_tuple(self.execute_actions, ToolIntent, "program.execute_actions")
        _require_tuple(self.repair_actions, ToolIntent, "program.repair_actions")
        _require_tuple(self.claims, ClaimDraft, "program.claims")
        if not isinstance(self.response, str):
            raise TypeError("program.response must be a string")
        if self.clarification is not None and not isinstance(self.clarification, Clarification):
            raise TypeError("program.clarification must be Clarification or None")
        action_ids = tuple(
            action.action_id
            for action in self.explore_actions + self.execute_actions + self.repair_actions
        )
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("program action identifiers must be unique")
        known = set(action_ids)
        for draft in self.claims:
            referenced = set(draft.evidence_action_ids + draft.independent_evidence_action_ids)
            if not referenced.issubset(known):
                raise ValueError("claim draft references an unknown action")
        if self.clarification is None and not self.execute_actions:
            raise ValueError("executable programs require at least one execute action")


@runtime_checkable
class InvestigationPlanner(Protocol):
    def plan(self, request: InvestigationRequest) -> InvestigationProgram:
        ...


class StaticInvestigationPlanner:
    """Return a pre-validated program for contract tests and local adapters."""

    def __init__(self, program: InvestigationProgram) -> None:
        if not isinstance(program, InvestigationProgram):
            raise TypeError("program must be InvestigationProgram")
        self._program = program

    def plan(self, request: InvestigationRequest) -> InvestigationProgram:
        if not isinstance(request, InvestigationRequest):
            raise TypeError("request must be InvestigationRequest")
        return self._program


@dataclass(frozen=True, slots=True)
class _SqlCase:
    case_id: str
    primary_sql: str
    independent_sql: str
    definition: str


_ALL_TIME = _SqlCase(
    "net_revenue_all_time",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount
    FROM refunds
    GROUP BY order_id
)
SELECT
    CAST('all_time_net_revenue' AS VARCHAR) AS claim_key,
    CAST(SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
WHERE o.status = 'paid'
""".strip(),
    """
SELECT
    CAST('all_time_net_revenue' AS VARCHAR) AS claim_key,
    CAST(
        (SELECT COALESCE(SUM(gross_amount), 0) FROM orders WHERE status = 'paid')
        -
        (SELECT COALESCE(SUM(r.refund_amount), 0)
         FROM refunds AS r
         WHERE EXISTS (
             SELECT 1 FROM orders AS o
             WHERE o.order_id = r.order_id AND o.status = 'paid'
         ))
        AS DECIMAL(12, 2)
    ) AS claim_value
""".strip(),
    "All-time net revenue is paid-order gross less every recorded refund for those orders.",
)

_ORDER_MONTH = _SqlCase(
    "net_revenue_by_order_month",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount
    FROM refunds
    GROUP BY order_id
), monthly_net AS (
    SELECT
        strftime(o.ordered_at, '%Y_%m') AS order_month,
        SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS net_revenue
    FROM orders AS o
    LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
    WHERE o.status = 'paid'
    GROUP BY order_month
)
SELECT
    CAST('order_month_' || order_month || '_net_revenue' AS VARCHAR) AS claim_key,
    CAST(net_revenue AS DECIMAL(12, 2)) AS claim_value
FROM monthly_net
ORDER BY claim_key
""".strip(),
    """
SELECT
    CAST('order_month_' || strftime(o.ordered_at, '%Y_%m') || '_net_revenue' AS VARCHAR) AS claim_key,
    CAST(SUM(
        o.gross_amount - (
            SELECT COALESCE(SUM(r.refund_amount), 0)
            FROM refunds AS r
            WHERE r.order_id = o.order_id
        )
    ) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
WHERE o.status = 'paid'
GROUP BY strftime(o.ordered_at, '%Y_%m')
ORDER BY claim_key
""".strip(),
    "Order-month net revenue attributes all refunds to the paid order's original month.",
)

_MARCH_ORDER_DATE = _SqlCase(
    "net_revenue_march_order_date",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount
    FROM refunds
    GROUP BY order_id
)
SELECT
    CAST('order_month_2024_03_net_revenue' AS VARCHAR) AS claim_key,
    CAST(SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
WHERE o.status = 'paid'
  AND o.ordered_at >= DATE '2024-03-01'
  AND o.ordered_at < DATE '2024-04-01'
""".strip(),
    """
SELECT
    CAST('order_month_2024_03_net_revenue' AS VARCHAR) AS claim_key,
    CAST(SUM(
        o.gross_amount - (
            SELECT COALESCE(SUM(r.refund_amount), 0)
            FROM refunds AS r
            WHERE r.order_id = o.order_id
        )
    ) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
WHERE o.status = 'paid'
  AND strftime(o.ordered_at, '%Y-%m') = '2024-03'
""".strip(),
    "March 2024 order-date net revenue attributes every recorded refund to the paid order's month.",
)

_MARCH_REFUND_DATE = _SqlCase(
    "net_revenue_march_refund_date",
    """
WITH march_gross AS (
    SELECT COALESCE(SUM(gross_amount), 0) AS amount
    FROM orders
    WHERE status = 'paid'
      AND ordered_at >= DATE '2024-03-01'
      AND ordered_at < DATE '2024-04-01'
), march_refunds AS (
    SELECT COALESCE(SUM(r.refund_amount), 0) AS amount
    FROM refunds AS r
    INNER JOIN orders AS o ON o.order_id = r.order_id
    WHERE o.status = 'paid'
      AND r.refunded_at >= DATE '2024-03-01'
      AND r.refunded_at < DATE '2024-04-01'
)
SELECT
    CAST('calendar_month_2024_03_net_revenue' AS VARCHAR) AS claim_key,
    CAST(g.amount - r.amount AS DECIMAL(12, 2)) AS claim_value
FROM march_gross AS g
CROSS JOIN march_refunds AS r
""".strip(),
    """
SELECT
    CAST('calendar_month_2024_03_net_revenue' AS VARCHAR) AS claim_key,
    CAST(
        (SELECT COALESCE(SUM(gross_amount), 0)
         FROM orders
         WHERE status = 'paid' AND strftime(ordered_at, '%Y-%m') = '2024-03')
        -
        (SELECT COALESCE(SUM(r.refund_amount), 0)
         FROM refunds AS r
         WHERE strftime(r.refunded_at, '%Y-%m') = '2024-03'
           AND EXISTS (
               SELECT 1 FROM orders AS o
               WHERE o.order_id = r.order_id AND o.status = 'paid'
           ))
        AS DECIMAL(12, 2)
    ) AS claim_value
""".strip(),
    "March 2024 refund-date net revenue subtracts refunds processed in March from paid-order gross booked in March.",
)


def _cutoff_case(date_text: str) -> _SqlCase:
    key_date = date_text.replace("-", "_")
    return _SqlCase(
        "net_revenue_cutoff",
        f"""
WITH refunds_by_cutoff AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount
    FROM refunds
    WHERE refunded_at <= DATE '{date_text}'
    GROUP BY order_id
)
SELECT
    CAST('net_revenue_as_of_{key_date}' AS VARCHAR) AS claim_key,
    CAST(SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
LEFT JOIN refunds_by_cutoff AS r ON r.order_id = o.order_id
WHERE o.status = 'paid' AND o.ordered_at <= DATE '{date_text}'
""".strip(),
        f"""
SELECT
    CAST('net_revenue_as_of_{key_date}' AS VARCHAR) AS claim_key,
    CAST(
        (SELECT COALESCE(SUM(gross_amount), 0)
         FROM orders
         WHERE status = 'paid' AND ordered_at <= DATE '{date_text}')
        -
        (SELECT COALESCE(SUM(r.refund_amount), 0)
         FROM refunds AS r
         WHERE r.refunded_at <= DATE '{date_text}'
           AND EXISTS (
               SELECT 1 FROM orders AS o
               WHERE o.order_id = r.order_id
                 AND o.status = 'paid'
                 AND o.ordered_at <= DATE '{date_text}'
           ))
        AS DECIMAL(12, 2)
    ) AS claim_value
""".strip(),
        f"Cutoff net revenue includes paid orders placed by {date_text} and refunds processed by that date.",
    )


_MARCH_MONTH_END = _cutoff_case("2024-03-31")


def _order_case(order_id: str) -> _SqlCase:
    normalized = order_id.lower()
    return _SqlCase(
        "order_refund_detail",
        f"""
WITH order_refund_summary AS (
    SELECT
        o.gross_amount,
        COUNT(r.refund_id) AS refund_event_count,
        COALESCE(SUM(r.refund_amount), 0) AS refund_amount
    FROM orders AS o
    LEFT JOIN refunds AS r ON r.order_id = o.order_id
    WHERE o.order_id = '{order_id}' AND o.status = 'paid'
    GROUP BY o.order_id, o.gross_amount
), claims AS (
    SELECT '{normalized}_gross_amount' AS claim_key, gross_amount AS claim_value FROM order_refund_summary
    UNION ALL SELECT '{normalized}_refund_amount', refund_amount FROM order_refund_summary
    UNION ALL SELECT '{normalized}_refund_event_count', refund_event_count FROM order_refund_summary
    UNION ALL SELECT '{normalized}_net_revenue', gross_amount - refund_amount FROM order_refund_summary
)
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM claims ORDER BY claim_key
""".strip(),
        f"""
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM (
    SELECT '{normalized}_gross_amount' AS claim_key,
           (SELECT gross_amount FROM orders WHERE order_id = '{order_id}' AND status = 'paid') AS claim_value
    UNION ALL
    SELECT '{normalized}_refund_amount',
           (SELECT COALESCE(SUM(refund_amount), 0) FROM refunds WHERE order_id = '{order_id}')
    UNION ALL
    SELECT '{normalized}_refund_event_count',
           (SELECT COUNT(*) FROM refunds WHERE order_id = '{order_id}')
    UNION ALL
    SELECT '{normalized}_net_revenue',
           (SELECT gross_amount FROM orders WHERE order_id = '{order_id}' AND status = 'paid')
           - (SELECT COALESCE(SUM(refund_amount), 0) FROM refunds WHERE order_id = '{order_id}')
) AS independent_claims
ORDER BY claim_key
""".strip(),
        f"Paid order {order_id} gross, aggregated refunds, refund count, and net revenue.",
    )


_EXCLUDE_CANCELLED = _SqlCase(
    "exclude_cancelled_orders",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount FROM refunds GROUP BY order_id
), paid_summary AS (
    SELECT COUNT(*) AS paid_order_count,
           SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS net_revenue
    FROM orders AS o
    LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
    WHERE o.status = 'paid'
), cancelled_summary AS (
    SELECT COUNT(*) AS cancelled_order_count FROM orders WHERE status = 'cancelled'
), claims AS (
    SELECT 'included_paid_order_count' AS claim_key, paid_order_count AS claim_value FROM paid_summary
    UNION ALL SELECT 'excluded_cancelled_order_count', cancelled_order_count FROM cancelled_summary
    UNION ALL SELECT 'net_revenue_excluding_cancelled_orders', net_revenue FROM paid_summary
)
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM claims ORDER BY claim_key
""".strip(),
    """
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM (
    SELECT 'included_paid_order_count' AS claim_key,
           (SELECT COUNT(*) FROM orders WHERE status = 'paid') AS claim_value
    UNION ALL
    SELECT 'excluded_cancelled_order_count',
           (SELECT COUNT(*) FROM orders WHERE status = 'cancelled')
    UNION ALL
    SELECT 'net_revenue_excluding_cancelled_orders',
           (SELECT COALESCE(SUM(gross_amount), 0) FROM orders WHERE status = 'paid')
           - (SELECT COALESCE(SUM(r.refund_amount), 0)
              FROM refunds AS r
              WHERE EXISTS (
                  SELECT 1 FROM orders AS o
                  WHERE o.order_id = r.order_id AND o.status = 'paid'
              ))
) AS independent_claims
ORDER BY claim_key
""".strip(),
    "Paid-order net revenue excludes cancelled orders and their linked refund records.",
)

_PARTIAL_REFUNDS = _SqlCase(
    "partial_refunds_by_order",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount FROM refunds GROUP BY order_id
), partial_refunds AS (
    SELECT o.order_id, o.gross_amount - r.refund_amount AS net_revenue
    FROM orders AS o
    INNER JOIN refunds_by_order AS r ON r.order_id = o.order_id
    WHERE o.status = 'paid' AND r.refund_amount > 0 AND r.refund_amount < o.gross_amount
)
SELECT CAST('partial_refund_' || lower(order_id) || '_net_revenue' AS VARCHAR) AS claim_key,
       CAST(net_revenue AS DECIMAL(12, 2)) AS claim_value
FROM partial_refunds ORDER BY claim_key
""".strip(),
    """
SELECT CAST('partial_refund_' || lower(o.order_id) || '_net_revenue' AS VARCHAR) AS claim_key,
       CAST(o.gross_amount - (
           SELECT COALESCE(SUM(r.refund_amount), 0)
           FROM refunds AS r WHERE r.order_id = o.order_id
       ) AS DECIMAL(12, 2)) AS claim_value
FROM orders AS o
WHERE o.status = 'paid'
  AND (SELECT COALESCE(SUM(r.refund_amount), 0) FROM refunds AS r WHERE r.order_id = o.order_id) > 0
  AND (SELECT COALESCE(SUM(r.refund_amount), 0) FROM refunds AS r WHERE r.order_id = o.order_id) < o.gross_amount
ORDER BY claim_key
""".strip(),
    "Partial-refund net revenue uses total refunds per paid order, including later-month refunds.",
)

_CROSS_MONTH = _SqlCase(
    "cross_month_refunds",
    """
WITH cross_month_refunds AS (
    SELECT r.refund_id, r.order_id, r.refund_amount
    FROM refunds AS r
    INNER JOIN orders AS o ON o.order_id = r.order_id
    WHERE o.status = 'paid' AND r.refund_amount > 0
      AND date_trunc('month', r.refunded_at) <> date_trunc('month', o.ordered_at)
), claims AS (
    SELECT 'cross_month_refund_event_count' AS claim_key, COUNT(*) AS claim_value FROM cross_month_refunds
    UNION ALL SELECT 'cross_month_refund_order_count', COUNT(DISTINCT order_id) FROM cross_month_refunds
    UNION ALL SELECT 'cross_month_refund_amount', COALESCE(SUM(refund_amount), 0) FROM cross_month_refunds
)
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM claims ORDER BY claim_key
""".strip(),
    """
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM (
    SELECT 'cross_month_refund_event_count' AS claim_key, COUNT(*) AS claim_value
    FROM refunds AS r
    WHERE r.refund_amount > 0
      AND EXISTS (
          SELECT 1 FROM orders AS o WHERE o.order_id = r.order_id AND o.status = 'paid'
            AND strftime(o.ordered_at, '%Y-%m') <> strftime(r.refunded_at, '%Y-%m')
      )
    UNION ALL
    SELECT 'cross_month_refund_order_count', COUNT(DISTINCT r.order_id)
    FROM refunds AS r
    WHERE r.refund_amount > 0
      AND EXISTS (
          SELECT 1 FROM orders AS o WHERE o.order_id = r.order_id AND o.status = 'paid'
            AND strftime(o.ordered_at, '%Y-%m') <> strftime(r.refunded_at, '%Y-%m')
      )
    UNION ALL
    SELECT 'cross_month_refund_amount', COALESCE(SUM(r.refund_amount), 0)
    FROM refunds AS r
    WHERE r.refund_amount > 0
      AND EXISTS (
          SELECT 1 FROM orders AS o WHERE o.order_id = r.order_id AND o.status = 'paid'
            AND strftime(o.ordered_at, '%Y-%m') <> strftime(r.refunded_at, '%Y-%m')
      )
) AS independent_claims
ORDER BY claim_key
""".strip(),
    "Cross-month refunds are positive paid-order refund events processed outside the order month.",
)

_NO_POSITIVE_REFUNDS = _SqlCase(
    "orders_without_positive_refunds",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount FROM refunds GROUP BY order_id
), no_positive_refund_orders AS (
    SELECT o.order_id, o.gross_amount
    FROM orders AS o
    LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
    WHERE o.status = 'paid' AND COALESCE(r.refund_amount, 0) = 0
), claims AS (
    SELECT 'orders_without_positive_refunds_count' AS claim_key, COUNT(*) AS claim_value
    FROM no_positive_refund_orders
    UNION ALL
    SELECT 'orders_without_positive_refunds_net_revenue', COALESCE(SUM(gross_amount), 0)
    FROM no_positive_refund_orders
    UNION ALL
    SELECT 'zero_amount_refund_event_count', COUNT(*) FROM refunds WHERE refund_amount = 0
)
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM claims ORDER BY claim_key
""".strip(),
    """
SELECT CAST(claim_key AS VARCHAR) AS claim_key,
       CAST(claim_value AS DECIMAL(12, 2)) AS claim_value
FROM (
    SELECT 'orders_without_positive_refunds_count' AS claim_key, COUNT(*) AS claim_value
    FROM orders AS o
    WHERE o.status = 'paid'
      AND NOT EXISTS (
          SELECT 1 FROM refunds AS r WHERE r.order_id = o.order_id AND r.refund_amount > 0
      )
    UNION ALL
    SELECT 'orders_without_positive_refunds_net_revenue', COALESCE(SUM(o.gross_amount), 0)
    FROM orders AS o
    WHERE o.status = 'paid'
      AND NOT EXISTS (
          SELECT 1 FROM refunds AS r WHERE r.order_id = o.order_id AND r.refund_amount > 0
      )
    UNION ALL
    SELECT 'zero_amount_refund_event_count', COUNT(*) FROM refunds WHERE refund_amount = 0
) AS independent_claims
ORDER BY claim_key
""".strip(),
    "Paid orders with no positive refunds retain gross revenue; zero-value refund events are counted separately.",
)

_REGION = _SqlCase(
    "net_revenue_by_customer_region",
    """
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refund_amount FROM refunds GROUP BY order_id
), regional_net AS (
    SELECT c.region, SUM(o.gross_amount - COALESCE(r.refund_amount, 0)) AS net_revenue
    FROM orders AS o
    INNER JOIN customers AS c ON c.customer_id = o.customer_id
    LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
    WHERE o.status = 'paid'
    GROUP BY c.region
)
SELECT CAST('region_' || region || '_net_revenue' AS VARCHAR) AS claim_key,
       CAST(net_revenue AS DECIMAL(12, 2)) AS claim_value
FROM regional_net ORDER BY claim_key
""".strip(),
    """
SELECT CAST('region_' || c.region || '_net_revenue' AS VARCHAR) AS claim_key,
       CAST(SUM(
           o.gross_amount - (
               SELECT COALESCE(SUM(r.refund_amount), 0)
               FROM refunds AS r WHERE r.order_id = o.order_id
           )
       ) AS DECIMAL(12, 2)) AS claim_value
FROM customers AS c
INNER JOIN orders AS o ON o.customer_id = c.customer_id
WHERE o.status = 'paid'
GROUP BY c.region
ORDER BY claim_key
""".strip(),
    "Regional net revenue groups paid orders by customer region after all recorded refunds.",
)


class OrderRefundNetRevenuePlanner:
    """Deterministic vertical slice for the versioned order/refund Golden domain."""

    clarification_question = (
        "Should March net revenue be grouped by order date, by refund processing date, "
        "or calculated as a month-end cutoff?"
    )

    def supports(self, objective: str) -> bool:
        if not isinstance(objective, str) or not objective.strip():
            return False
        lowered = objective.lower()
        if self._needs_month_clarification(lowered):
            return True
        try:
            self._select_case(objective, lowered)
        except UnsupportedInvestigationError:
            return False
        return True

    def plan(self, request: InvestigationRequest) -> InvestigationProgram:
        if not isinstance(request, InvestigationRequest):
            raise TypeError("request must be InvestigationRequest")
        objective = request.objective.strip()
        lowered = objective.lower()
        if self._needs_month_clarification(lowered):
            return InvestigationProgram(
                plan=(),
                hypotheses=(),
                explore_actions=(),
                execute_actions=(),
                repair_actions=(),
                claims=(),
                response="",
                clarification=Clarification(self.clarification_question),
            )

        sql_case = self._select_case(objective, lowered)
        primary_id = f"sql-{sql_case.case_id}-primary"
        independent_id = f"sql-{sql_case.case_id}-independent"
        return InvestigationProgram(
            plan=(
                PlanStep("inspect-schema", "Inspect the authorized project catalog."),
                PlanStep("compute-claims", "Execute a read-only SQL calculation."),
                PlanStep("cross-check", "Execute an independently authored SQL cross-check."),
                PlanStep("verify", "Verify row shape, evidence, and cross-check agreement."),
            ),
            hypotheses=(
                Hypothesis(
                    "refund-cardinality",
                    "Refunds must be aggregated without duplicating order gross amounts.",
                ),
            ),
            explore_actions=(
                ToolIntent(
                    "catalog-orders-refunds",
                    "inspect_catalog",
                    "Confirm the authorized project exposes the expected source tables.",
                    "catalog",
                    {"operation": "list_tables"},
                    f"{request.run_id}:catalog",
                ),
            ),
            execute_actions=(
                ToolIntent(
                    primary_id,
                    "execute_read_sql",
                    "Calculate the requested claim rows.",
                    "read_sql",
                    {"sql": sql_case.primary_sql, "limit": 1000},
                    f"{request.run_id}:{sql_case.case_id}:primary",
                ),
                ToolIntent(
                    independent_id,
                    "execute_read_sql",
                    "Cross-check the claim rows with a separately authored query.",
                    "read_sql",
                    {"sql": sql_case.independent_sql, "limit": 1000},
                    f"{request.run_id}:{sql_case.case_id}:independent",
                ),
            ),
            repair_actions=(),
            claims=(
                ClaimDraft(
                    claim_id=sql_case.case_id,
                    statement="{claim_key}: {claim_value}",
                    evidence_action_ids=(primary_id,),
                    definition=sql_case.definition,
                    value_key="claim_value",
                    key_number=True,
                    independent_evidence_action_ids=(independent_id,),
                ),
            ),
            response="",
        )

    @staticmethod
    def _needs_month_clarification(lowered: str) -> bool:
        mentions_month = "march" in lowered or "3月" in lowered or "三月" in lowered
        has_metric = "net revenue" in lowered or "净收入" in lowered or "净营收" in lowered
        attribution = (
            "order date",
            "order month",
            "ordered_at",
            "refund date",
            "refund processing",
            "refunded_at",
            "month-end",
            "cutoff",
            "订单月",
            "退款月",
            "截止",
        )
        return mentions_month and has_metric and not any(value in lowered for value in attribution)

    @staticmethod
    def _select_case(objective: str, lowered: str) -> _SqlCase:
        mentions_march = "march" in lowered or "3月" in lowered or "三月" in lowered
        if mentions_march:
            if any(value in lowered for value in ("order date", "order month", "ordered_at", "订单月")):
                return _MARCH_ORDER_DATE
            if any(value in lowered for value in ("refund date", "refund processing", "refunded_at", "退款月")):
                return _MARCH_REFUND_DATE
            if any(value in lowered for value in ("month-end", "cutoff", "截止")):
                return _MARCH_MONTH_END
        if "cross-month" in lowered or "different calendar month" in lowered or "跨月" in lowered:
            return _CROSS_MONTH
        if "no positive refund" in lowered or "zero-value refund" in lowered or "无正退款" in lowered:
            return _NO_POSITIVE_REFUNDS
        if "partial refund" in lowered or "部分退款" in lowered:
            return _PARTIAL_REFUNDS
        if "customer region" in lowered or "by region" in lowered or "地区" in lowered:
            return _REGION
        if "cancelled" in lowered and ("included" in lowered or "excluded" in lowered or "excluding" in lowered):
            return _EXCLUDE_CANCELLED
        order_match = re.search(r"\bO\d+\b", objective, flags=re.IGNORECASE)
        if order_match:
            return _order_case(order_match.group(0).upper())
        date_match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", objective)
        if date_match and any(value in lowered for value in ("as of", "cutoff", "on or before", "截止")):
            return _cutoff_case(date_match.group(1))
        if any(value in lowered for value in ("order month", "month the order", "订单月")):
            return _ORDER_MONTH
        if any(value in lowered for value in ("net revenue", "净收入", "净营收")):
            return _ALL_TIME
        raise UnsupportedInvestigationError(
            "The deterministic investigation planner currently supports order/refund net-revenue objectives."
        )


@dataclass(frozen=True, slots=True)
class InvestigationResult:
    outcome: InvestigationOutcome
    response: str
    state: AgentRunState
    clarification: Clarification | None = None
    tool_observations: Mapping[str, ToolObservation] = field(default_factory=dict)
    verification_report: VerificationReport | None = None
    tool_calls_used: int = 0
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.outcome, InvestigationOutcome):
            raise TypeError("result.outcome must be InvestigationOutcome")
        if not isinstance(self.response, str):
            raise TypeError("result.response must be a string")
        if not isinstance(self.state, AgentRunState):
            raise TypeError("result.state must be AgentRunState")
        if self.clarification is not None and not isinstance(self.clarification, Clarification):
            raise TypeError("result.clarification must be Clarification or None")
        if not isinstance(self.tool_observations, Mapping) or any(
            not isinstance(value, ToolObservation) for value in self.tool_observations.values()
        ):
            raise TypeError("result.tool_observations must map action ids to ToolObservation")
        object.__setattr__(
            self,
            "tool_observations",
            MappingProxyType(dict(self.tool_observations)),
        )
        if self.verification_report is not None and not isinstance(
            self.verification_report,
            VerificationReport,
        ):
            raise TypeError("result.verification_report must be VerificationReport or None")
        if type(self.tool_calls_used) is not int or self.tool_calls_used < 0:
            raise ValueError("result.tool_calls_used must be a non-negative integer")
        if type(self.limitations) is not tuple or any(
            not isinstance(value, str) or not value.strip() for value in self.limitations
        ):
            raise TypeError("result.limitations must be a tuple of non-empty strings")


EventSink = Callable[[str, Mapping[str, str]], None]


class InvestigationGraph:
    """Run one bounded investigation through explicit Harness phases."""

    def __init__(
        self,
        *,
        gateway: ToolGateway,
        grant: CapabilityGrant,
        planner: InvestigationPlanner,
        journal: InMemoryRunJournal | None = None,
        kernel: HarnessKernel | None = None,
        verifier_registry: VerifierRegistry | None = None,
        verification_loop: BoundedVerificationLoop | None = None,
        run_store: SQLiteRunStore | None = None,
        version_manifest: RunVersionManifest | None = None,
        context_snapshot: ContextSnapshot | None = None,
        event_sink: EventSink | None = None,
        max_replans: int = 2,
    ) -> None:
        if not isinstance(gateway, ToolGateway):
            raise TypeError("gateway must be ToolGateway")
        if not isinstance(grant, CapabilityGrant):
            raise TypeError("grant must be CapabilityGrant")
        if not isinstance(planner, InvestigationPlanner):
            raise TypeError("planner must satisfy InvestigationPlanner")
        durable_values = (run_store, version_manifest, context_snapshot)
        if any(value is not None for value in durable_values) and not all(
            value is not None for value in durable_values
        ):
            raise ValueError(
                "run_store, version_manifest, and context_snapshot must be provided together"
            )
        if run_store is not None and not isinstance(run_store, SQLiteRunStore):
            raise TypeError("run_store must be SQLiteRunStore")
        if version_manifest is not None and not isinstance(version_manifest, RunVersionManifest):
            raise TypeError("version_manifest must be RunVersionManifest")
        if context_snapshot is not None and not isinstance(context_snapshot, ContextSnapshot):
            raise TypeError("context_snapshot must be ContextSnapshot")
        if event_sink is not None and not callable(event_sink):
            raise TypeError("event_sink must be callable")
        self._gateway = gateway
        self._grant = grant
        self._planner = planner
        self._journal = journal or InMemoryRunJournal()
        self._kernel = kernel or HarnessKernel()
        self._verifiers = verifier_registry or VerifierRegistry(
            (
                EvidencePresenceVerifier(),
                SQLResultVerifier(
                    required_columns=("claim_key", "claim_value"),
                    non_null_columns=("claim_key", "claim_value"),
                ),
            )
        )
        self._verification_loop = verification_loop or BoundedVerificationLoop(max_rounds=1)
        self._run_store = run_store
        self._version_manifest = version_manifest
        self._context_snapshot = context_snapshot
        self._event_sink = event_sink
        if type(max_replans) is not int or not 0 <= max_replans <= 4:
            raise ValueError("max_replans must be between zero and four")
        self._max_replans = max_replans
        self._replans_used = 0

    def run(
        self,
        request: InvestigationRequest,
        *,
        cancellation_token: threading.Event | None = None,
    ) -> InvestigationResult:
        if not isinstance(request, InvestigationRequest):
            raise TypeError("request must be InvestigationRequest")
        if request.project_id != self._grant.project_id:
            raise PermissionError("request project does not match the capability grant")

        observations: dict[str, ToolObservation] = {}
        report: VerificationReport | None = None
        initial = self._kernel.start(
            run_id=request.run_id,
            task_kind=TaskKind.INVESTIGATION,
            objective=Objective(request.objective),
            budget=request.budget,
        )
        state = self._create(initial, project_id=request.project_id)
        if self._cancelled(cancellation_token):
            state = self._commit(state, self._kernel.cancel(state, reason="cancelled before planning"))
            return self._result(state, observations=observations)

        self._replans_used = 0
        state, program = self._plan(request, state, cancellation_token=cancellation_token)
        if program is None:
            return self._result(state, observations=observations)

        if program.clarification is not None:
            state = self._apply(
                state,
                StatePatch(),
                RunPhase.CLARIFY,
                progress="The objective requires a business-definition clarification.",
            )
            if state.phase is RunPhase.FAILED:
                return self._result(state, observations=observations)
            state = self._apply(
                state,
                StatePatch(),
                RunPhase.WAITING_INPUT,
                progress=program.clarification.question,
            )
            if self._run_store is not None and state.phase is RunPhase.WAITING_INPUT:
                self._run_store.interrupt(
                    request.run_id,
                    reason=program.clarification.question,
                    expected_revision=state.revision,
                    context_snapshot=self._context_snapshot,
                )
            return self._result(
                state,
                response=program.clarification.question,
                clarification=program.clarification,
                observations=observations,
            )

        state = self._apply(
            state,
            StatePatch(),
            RunPhase.PLAN,
            progress="Investigation objective accepted.",
        )
        return self._run_program(
            request,
            state,
            program,
            observations,
            cancellation_token=cancellation_token,
        )

    def _plan(
        self, request: InvestigationRequest, state: AgentRunState, *,
        cancellation_token: threading.Event | None, feedback: str | None = None,
    ) -> tuple[AgentRunState, InvestigationProgram | None]:
        """Keep resource ownership in the graph, including failed model calls."""
        controlled = getattr(self._planner, "plan_controlled", None)

        def reserve(*, model_calls: int = 0, tool_calls: int = 0) -> None:
            nonlocal state
            if self._cancelled(cancellation_token):
                raise InterruptedError("planning cancelled")
            state = self._commit(state, self._kernel.record_usage(
                state, model_calls=model_calls, tool_calls=tool_calls,
            ))
            if state.phase is RunPhase.FAILED:
                raise InterruptedError("planning budget exhausted")

        def update_snapshot(snapshot: ContextSnapshot) -> None:
            if not isinstance(snapshot, ContextSnapshot) or snapshot.project_id != request.project_id:
                raise PermissionError("context project mismatch")
            self._context_snapshot = snapshot

        while True:
            try:
                if self._cancelled(cancellation_token):
                    raise InterruptedError("planning cancelled")
                if callable(controlled):
                    if (
                        state.budget.steps_used >= state.budget.max_steps
                        or state.budget.model_calls_used >= state.budget.max_model_calls
                    ):
                        # Fail before context I/O when no model attempt can be made.
                        reserve(model_calls=1)
                    arguments = {
                        "before_model_call": lambda: reserve(model_calls=1),
                        "before_tool_call": lambda: reserve(tool_calls=1),
                        "cancellation_token": cancellation_token,
                        "feedback": feedback,
                        "snapshot_sink": update_snapshot,
                        "state_provider": lambda: state,
                    }
                    parameters = inspect.signature(controlled).parameters
                    program = controlled(request, **{
                        key: value for key, value in arguments.items() if key in parameters
                    })
                else:
                    program = self._planner.plan(request)
                if self._cancelled(cancellation_token):
                    raise InterruptedError("planning cancelled")
                if not isinstance(program, InvestigationProgram):
                    raise TypeError("planner must return InvestigationProgram")
                return state, program
            except Exception as error:
                if state.phase in {RunPhase.FAILED, RunPhase.CANCELLED}:
                    return state, None
                if self._cancelled(cancellation_token):
                    state = self._commit(state, self._kernel.cancel(state, reason="cancelled during planning"))
                    return state, None
                if callable(controlled) and isinstance(error, (ValueError, TypeError)) and self._replans_used < self._max_replans:
                    self._replans_used += 1
                    # Raw provider exceptions can contain credentials or source values.
                    feedback = "The previous plan failed structured validation. Return a valid read-only program."
                    continue
                code = "unsupported_investigation" if isinstance(error, UnsupportedInvestigationError) else "planning_failed"
                state = self._fail(state, code, "The planner could not produce a valid authorized investigation.")
                return state, None

    def _replan(
        self, request: InvestigationRequest, state: AgentRunState,
        observations: dict[str, ToolObservation], *, cancellation_token: threading.Event | None,
        reason: str,
    ) -> InvestigationResult:
        if self._cancelled(cancellation_token):
            state = self._commit(state, self._kernel.cancel(state, reason="cancelled before replanning"))
            return self._result(state, observations=observations)
        if not callable(getattr(self._planner, "plan_controlled", None)) or self._replans_used >= self._max_replans:
            state = self._fail(state, "replanning_exhausted", "No further authorized planning attempt remains.")
            return self._result(state, observations=observations)
        self._replans_used += 1
        if state.phase is not RunPhase.PLAN:
            state = self._apply(state, StatePatch(), RunPhase.PLAN, progress="Replanning from tool and verification feedback.")
        if state.phase is RunPhase.FAILED:
            return self._result(state, observations=observations)
        # Metadata-only feedback: no result cells, samples, or raw driver errors.
        feedback = json.dumps({"reason": reason, "actions": [
            {"action_id": action_id, "ok": item.ok, "status": item.status.value}
            for action_id, item in list(observations.items())[-12:]
        ]}, ensure_ascii=False)
        state, program = self._plan(request, state, cancellation_token=cancellation_token, feedback=feedback)
        if program is None:
            return self._result(state, observations=observations)
        if program.clarification is not None:
            state = self._apply(state, StatePatch(), RunPhase.WAITING_INPUT, progress=program.clarification.question)
            if self._run_store is not None and state.phase is RunPhase.WAITING_INPUT:
                self._run_store.interrupt(request.run_id, reason=program.clarification.question,
                    expected_revision=state.revision, context_snapshot=self._context_snapshot)
            return self._result(state, response=program.clarification.question,
                clarification=program.clarification, observations=observations)
        return self._run_program(request, state, program, observations, cancellation_token=cancellation_token)

    def _run_program(
        self,
        request: InvestigationRequest,
        state: AgentRunState,
        program: InvestigationProgram,
        observations: dict[str, ToolObservation],
        *,
        cancellation_token: threading.Event | None,
    ) -> InvestigationResult:
        if state.phase in {RunPhase.FAILED, RunPhase.CANCELLED}:
            return self._result(state, observations=observations)
        if state.phase is not RunPhase.PLAN:
            raise ValueError("program execution must start from the PLAN phase")
        next_phase = RunPhase.EXPLORE if program.explore_actions else RunPhase.EXECUTE
        state = self._apply(
            state,
            StatePatch(replace_plan=program.plan, append_hypotheses=program.hypotheses),
            next_phase,
            progress="Investigation plan recorded.",
        )

        if program.explore_actions:
            state, failed = self._execute_batch(
                request,
                state,
                program.explore_actions,
                observations,
                success_phase=RunPhase.EXECUTE,
                failure_phase=RunPhase.FAILED,
                cancellation_token=cancellation_token,
            )
            if failed or state.phase in {RunPhase.CANCELLED, RunPhase.FAILED}:
                return self._result(state, observations=observations)

        state, failed = self._execute_batch(
            request,
            state,
            program.execute_actions,
            observations,
            success_phase=RunPhase.VERIFY,
            failure_phase=RunPhase.REPAIR if program.repair_actions else (
                RunPhase.PLAN if callable(getattr(self._planner, "plan_controlled", None)) else RunPhase.FAILED
            ),
            cancellation_token=cancellation_token,
        )
        if state.phase in {RunPhase.CANCELLED, RunPhase.FAILED}:
            return self._result(state, observations=observations)

        if failed and not program.repair_actions:
            return self._replan(request, state, observations, cancellation_token=cancellation_token,
                reason="An authorized SQL action failed. Check identifiers and SQL against the context.")

        if failed and program.repair_actions:
            state = self._apply(
                state,
                StatePatch(),
                RunPhase.EXECUTE,
                progress="Applying the single bounded repair attempt.",
            )
            state, _ = self._execute_batch(
                request,
                state,
                program.repair_actions,
                observations,
                success_phase=RunPhase.VERIFY,
                failure_phase=RunPhase.FAILED,
                cancellation_token=cancellation_token,
            )
            if state.phase in {RunPhase.CANCELLED, RunPhase.FAILED}:
                return self._result(state, observations=observations)

        if self._cancelled(cancellation_token):
            state = self._commit(state, self._kernel.cancel(state, reason="cancelled before verification"))
            return self._result(state, observations=observations)
        candidates, sql_rows = self._build_candidates(program, observations)
        if not candidates:
            return self._replan(request, state, observations, cancellation_token=cancellation_token,
                reason="No result-backed claim was produced; include valid claim_key/claim_value SQL and evidence.")
        if len({candidate.claim_id for candidate in candidates}) != len(candidates):
            return self._replan(request, state, observations, cancellation_token=cancellation_token,
                reason="Claim keys must be unique across the complete result; remove duplicate claims.")
        verification_context = VerificationContext(
            sql_rows=sql_rows,
            expected_outcome="succeeded",
            actual_outcome="succeeded",
        )
        report = self._verification_loop.run(
            registry=self._verifiers,
            candidates=candidates,
            context=verification_context,
        )
        harness_update = report.to_harness_update(candidates)
        limitations = tuple(limitation.message for limitation in report.limitations)
        if report.decision not in {
            VerificationDecision.PASS,
            VerificationDecision.PASS_WITH_LIMITATIONS,
        }:
            if callable(getattr(self._planner, "plan_controlled", None)):
                return self._replan(request, state, observations, cancellation_token=cancellation_token,
                    reason="Independent verification did not confirm the claims. Recheck metric definition and joins.")
            failures = harness_update.patch.append_failures or (
                RunFailure(
                    f"verification.{report.decision.value}",
                    "Verification did not authorize synthesis.",
                ),
            )
            state = self._apply(
                state,
                StatePatch(append_failures=failures),
                RunPhase.FAILED,
                stop_reason=StopReason.FAILED,
                progress=f"Verification stopped with {report.decision.value}.",
            )
            return self._result(
                state,
                observations=observations,
                report=report,
                limitations=limitations,
            )

        if self._cancelled(cancellation_token):
            state = self._commit(state, self._kernel.cancel(state, reason="cancelled before synthesis"))
            return self._result(state, observations=observations)
        state = self._apply(
            state,
            harness_update.patch,
            RunPhase.SYNTHESIZE,
            progress="Verified claims are ready for synthesis.",
        )
        if state.phase is RunPhase.FAILED:
            return self._result(state, observations=observations, report=report)
        if self._cancelled(cancellation_token):
            state = self._commit(state, self._kernel.cancel(state, reason="cancelled during synthesis"))
            return self._result(state, observations=observations, report=report)
        response = self._synthesize(program, candidates, report)
        state = self._apply(
            state,
            StatePatch(),
            RunPhase.COMPLETED,
            stop_reason=StopReason.COMPLETED,
            progress="Investigation completed with verified evidence.",
        )
        return self._result(
            state,
            response=response,
            observations=observations,
            report=report,
            limitations=limitations,
        )

    def resume(
        self,
        request: InvestigationRequest,
        user_input: InteractionInput,
        *,
        cancellation_token: threading.Event | None = None,
    ) -> InvestigationResult:
        """Resume an in-process waiting run with explicit typed input."""
        if not isinstance(user_input, InteractionInput):
            raise TypeError("user_input must be InteractionInput")
        if request.project_id != self._grant.project_id:
            raise PermissionError("request project does not match the capability grant")
        state = self._journal.snapshot(request.run_id)
        update = self._kernel.resume(state, user_input, RunPhase.PLAN)
        if self._run_store is not None:
            self._run_store.resume(
                request.run_id,
                expected_manifest=self._version_manifest,
                expected_revision=state.revision,
            )
        state = self._commit(state, update)
        planning_request = InvestigationRequest(
            run_id=request.run_id,
            project_id=request.project_id,
            objective=f"{request.objective}\nUser clarification: {user_input.content}",
            budget=request.budget,
        )
        state, program = self._plan(planning_request, state, cancellation_token=cancellation_token)
        if program is None:
            return self._result(state, observations={})
        if program.clarification is not None:
            state = self._apply(
                state,
                StatePatch(),
                RunPhase.WAITING_INPUT,
                progress=program.clarification.question,
            )
            if self._run_store is not None and state.phase is RunPhase.WAITING_INPUT:
                self._run_store.interrupt(
                    request.run_id,
                    reason=program.clarification.question,
                    expected_revision=state.revision,
                    context_snapshot=self._context_snapshot,
                )
            return self._result(
                state,
                response=program.clarification.question,
                clarification=program.clarification,
                observations={},
            )
        return self._run_program(
            planning_request,
            state,
            program,
            {},
            cancellation_token=cancellation_token,
        )

    def _execute_batch(
        self,
        request: InvestigationRequest,
        state: AgentRunState,
        intents: tuple[ToolIntent, ...],
        observations: dict[str, ToolObservation],
        *,
        success_phase: RunPhase,
        failure_phase: RunPhase,
        cancellation_token: threading.Event | None,
    ) -> tuple[AgentRunState, bool]:
        if state.phase in {RunPhase.FAILED, RunPhase.CANCELLED}:
            return state, True
        remaining = state.budget.max_tool_calls - state.budget.tool_calls_used
        if len(intents) > remaining or state.budget.steps_used >= state.budget.max_steps:
            state = self._apply(
                state,
                StatePatch(
                    append_failures=(
                        RunFailure(
                            "budget_exhausted",
                            "Tool-call budget is insufficient for the next bounded batch.",
                        ),
                    ),
                ),
                RunPhase.FAILED,
                stop_reason=StopReason.BUDGET_EXHAUSTED,
            )
            return state, True

        attempted: list[ToolIntent] = []
        graph_observations: list[Observation] = []
        artifacts = []
        failed = False
        cancelled = False
        for intent in intents:
            if self._cancelled(cancellation_token):
                cancelled = True
                break
            state = self._commit(state, self._kernel.record_usage(state, tool_calls=1))
            if state.phase is RunPhase.FAILED:
                return state, True
            attempted.append(intent)
            tool_request = ToolRequest(
                project_id=request.project_id,
                run_id=request.run_id,
                action_id=intent.action_id,
                tool_name=intent.tool_name,
                args=intent.args,
                idempotency_key=intent.idempotency_key,
            )
            observation = self._gateway.execute(
                tool_request,
                grant=self._grant,
                cancellation_token=cancellation_token,
            )
            observations[intent.action_id] = observation
            graph_observations.append(
                Observation(
                    f"observation-{intent.action_id}",
                    intent.action_id,
                    self._observation_summary(intent, observation),
                )
            )
            artifacts.extend(observation.artifact_refs)
            if observation.status is ToolStatus.CANCELLED:
                cancelled = True
                break
            if not observation.ok:
                failed = True

        patch = StatePatch(
            append_actions=tuple(intent.action() for intent in attempted),
            append_observations=tuple(graph_observations),
            append_artifacts=tuple(artifacts),
            append_failures=(
                (
                    RunFailure(
                        "tool_execution_failed",
                        "One or more authorized tool actions did not complete successfully.",
                    ),
                )
                if failed
                else ()
            ),
        )
        if cancelled:
            target = RunPhase.CANCELLED
            stop_reason = StopReason.CANCELLED
        else:
            target = failure_phase if failed else success_phase
            stop_reason = StopReason.FAILED if target is RunPhase.FAILED else None
        state = self._apply(
            state,
            patch,
            target,
            stop_reason=stop_reason,
            tool_calls=0,  # Each actual call was reserved and persisted before I/O.
            progress=f"Executed {len(attempted)} bounded tool action(s).",
        )
        return state, failed

    def _build_candidates(
        self,
        program: InvestigationProgram,
        observations: Mapping[str, ToolObservation],
    ) -> tuple[tuple[ClaimCandidate, ...], tuple[Mapping[str, Any], ...]]:
        candidates: list[ClaimCandidate] = []
        verification_rows: list[Mapping[str, Any]] = []
        for draft in program.claims:
            primary_rows = self._rows_for_actions(draft.evidence_action_ids, observations)
            if not primary_rows:
                return (), ()
            verification_rows.extend(primary_rows)
            primary_refs = self._evidence_refs(
                draft.evidence_action_ids,
                observations,
                independent=False,
            )
            independent_refs: tuple[EvidenceRef, ...] = ()
            for action_id in draft.independent_evidence_action_ids:
                independent_rows = self._rows_for_actions((action_id,), observations)
                if independent_rows and self._claim_maps_match(primary_rows, independent_rows):
                    independent_refs += self._evidence_refs(
                        (action_id,),
                        observations,
                        independent=True,
                    )
            for index, row in enumerate(primary_rows):
                key = row.get("claim_key")
                value = row.get(draft.value_key)
                if not isinstance(key, str) or not key.strip():
                    claim_id = draft.claim_id if len(primary_rows) == 1 else f"{draft.claim_id}-{index + 1}"
                else:
                    claim_id = key.strip()
                statement = self._format_statement(draft.statement, claim_id, value, row)
                candidates.append(
                    ClaimCandidate(
                        claim_id=claim_id,
                        statement=statement,
                        definition=draft.definition,
                        evidence=primary_refs + independent_refs,
                        confidence=1.0 if independent_refs else 0.6,
                        risk_level=RiskLevel.HIGH if draft.key_number else RiskLevel.MEDIUM,
                        key_number=draft.key_number,
                    )
                )
        return tuple(candidates), tuple(verification_rows)

    @staticmethod
    def _rows_for_actions(
        action_ids: tuple[str, ...],
        observations: Mapping[str, ToolObservation],
    ) -> tuple[Mapping[str, Any], ...]:
        rows: list[Mapping[str, Any]] = []
        for action_id in action_ids:
            observation = observations.get(action_id)
            if observation is None or not observation.ok:
                continue
            columns = observation.data.get("columns")
            raw_rows = observation.data.get("rows")
            if not isinstance(raw_rows, (list, tuple)):
                continue
            for raw in raw_rows:
                if isinstance(raw, Mapping):
                    rows.append(MappingProxyType(dict(raw)))
                    continue
                if isinstance(columns, (list, tuple)) and isinstance(raw, (list, tuple)):
                    if len(columns) == len(raw):
                        rows.append(
                            MappingProxyType(
                                {str(column): value for column, value in zip(columns, raw)}
                            )
                        )
        return tuple(rows)

    @staticmethod
    def _evidence_refs(
        action_ids: tuple[str, ...],
        observations: Mapping[str, ToolObservation],
        *,
        independent: bool,
    ) -> tuple[EvidenceRef, ...]:
        refs: list[EvidenceRef] = []
        for action_id in action_ids:
            observation = observations.get(action_id)
            if observation is None or not observation.ok:
                continue
            fingerprint = observation.fingerprint or f"tool:{action_id}"
            refs.append(
                EvidenceRef(
                    evidence_id=f"evidence-{action_id}",
                    kind="sql_result",
                    fingerprint=fingerprint,
                    independent=independent,
                    metadata={
                        "action_id": action_id,
                        "row_count": observation.data.get("row_count", 0),
                    },
                )
            )
        return tuple(refs)

    @staticmethod
    def _claim_maps_match(
        primary_rows: tuple[Mapping[str, Any], ...],
        independent_rows: tuple[Mapping[str, Any], ...],
    ) -> bool:
        try:
            return InvestigationGraph._claim_map(primary_rows) == InvestigationGraph._claim_map(
                independent_rows
            )
        except (InvalidOperation, TypeError, ValueError):
            return False

    @staticmethod
    def _claim_map(rows: tuple[Mapping[str, Any], ...]) -> Mapping[str, Decimal | str]:
        result: dict[str, Decimal | str] = {}
        for row in rows:
            key = row.get("claim_key")
            if not isinstance(key, str) or not key.strip() or key in result:
                raise ValueError("claim rows require unique non-empty claim_key values")
            raw = row.get("claim_value")
            if isinstance(raw, bool) or raw is None:
                raise TypeError("claim_value must be a non-null scalar")
            try:
                numeric = Decimal(str(raw))
            except InvalidOperation:
                result[key] = str(raw)
            else:
                if not numeric.is_finite():
                    raise ValueError("claim_value must be finite")
                result[key] = numeric.normalize()
        return MappingProxyType(result)

    @staticmethod
    def _format_statement(
        template: str,
        claim_key: str,
        claim_value: Any,
        row: Mapping[str, Any],
    ) -> str:
        values = dict(row)
        values.setdefault("claim_key", claim_key)
        values.setdefault("claim_value", claim_value)
        try:
            statement = template.format_map(values)
        except (KeyError, ValueError):
            statement = f"{claim_key}: {claim_value}"
        return statement if statement.strip() else f"{claim_key}: {claim_value}"

    @staticmethod
    def _synthesize(
        program: InvestigationProgram,
        candidates: tuple[ClaimCandidate, ...],
        report: VerificationReport,
    ) -> str:
        if program.response.strip():
            return program.response.strip()
        verified = set(report.verified_claim_ids)
        lines = [candidate.statement for candidate in candidates if candidate.claim_id in verified]
        if not lines:
            return "No claim was authorized for synthesis."
        response = "Verified results:\n" + "\n".join(f"- {line}" for line in lines)
        if report.limitations:
            response += "\nLimitations:\n" + "\n".join(
                f"- {limitation.message}" for limitation in report.limitations
            )
        return response

    def _create(self, initial: Any, *, project_id: str) -> AgentRunState:
        state = self._journal.create(initial)
        if self._run_store is not None:
            self._run_store.create_run(
                initial,
                version_manifest=self._version_manifest,
                context_snapshot=self._context_snapshot,
                metadata={"project_id": project_id},
            )
        self._emit_events(initial.events)
        return state

    def _commit(self, previous: AgentRunState, update: Any) -> AgentRunState:
        state = self._journal.commit(previous.revision, update)
        if self._run_store is not None:
            self._run_store.append_update(
                previous.revision,
                update,
                context_snapshot=self._context_snapshot,
                checkpoint=True,
            )
        self._emit_events(update.events)
        return state

    def _apply(
        self,
        state: AgentRunState,
        patch: StatePatch,
        phase: RunPhase,
        *,
        stop_reason: StopReason | None = None,
        progress: str | None = None,
        model_calls: int = 0,
        tool_calls: int = 0,
    ) -> AgentRunState:
        update = self._kernel.apply(
            state,
            NodeResult(
                patch=patch,
                transition=TransitionProposal(phase, stop_reason),
                progress=progress,
                model_calls=model_calls,
                tool_calls=tool_calls,
            ),
        )
        return self._commit(state, update)

    def _fail(self, state: AgentRunState, code: str, message: str) -> AgentRunState:
        return self._apply(
            state,
            StatePatch(append_failures=(RunFailure(code, message),)),
            RunPhase.FAILED,
            stop_reason=StopReason.FAILED,
        )

    def _emit_events(self, events: Sequence[Any]) -> None:
        if self._event_sink is None:
            return
        for event in events:
            self._event_sink(event.kind, event.data)

    @staticmethod
    def _cancelled(token: threading.Event | None) -> bool:
        return token is not None and token.is_set()

    @staticmethod
    def _observation_summary(intent: ToolIntent, observation: ToolObservation) -> str:
        if observation.ok:
            row_count = observation.data.get("row_count")
            suffix = f" ({row_count} row(s))" if isinstance(row_count, int) else ""
            return f"{intent.tool_name} completed{suffix}."
        return f"{intent.tool_name} stopped with {observation.failure_code or observation.status.value}."

    @staticmethod
    def _result(
        state: AgentRunState,
        *,
        response: str = "",
        clarification: Clarification | None = None,
        observations: Mapping[str, ToolObservation],
        report: VerificationReport | None = None,
        limitations: tuple[str, ...] = (),
    ) -> InvestigationResult:
        outcomes = {
            RunPhase.COMPLETED: InvestigationOutcome.SUCCEEDED,
            RunPhase.WAITING_INPUT: InvestigationOutcome.WAITING_INPUT,
            RunPhase.CANCELLED: InvestigationOutcome.CANCELLED,
        }
        return InvestigationResult(
            outcome=outcomes.get(state.phase, InvestigationOutcome.FAILED),
            response=response if state.phase in {RunPhase.COMPLETED, RunPhase.WAITING_INPUT} else "",
            state=state,
            clarification=clarification if state.phase is RunPhase.WAITING_INPUT else None,
            tool_observations=observations,
            verification_report=report,
            tool_calls_used=state.budget.tool_calls_used,
            limitations=limitations,
        )
