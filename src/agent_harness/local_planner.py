"""Model planning with graph-owned, metadata-only context discovery.

The wrapper is scoped to one Runtime run.  It never constructs a provider or
opens a database itself: every catalog read goes through the granted Gateway.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from .context import ContextCompiler, ContextSnapshot, NodeKind
from .investigation import (
    ClaimDraft,
    InvestigationProgram,
    InvestigationRequest,
    ToolIntent,
)
from .protocol import AgentRunState, Hypothesis, PlanStep
from .tools import CapabilityGrant, ToolGateway, ToolRequest


class ContextualInvestigationPlanner:
    def __init__(
        self, *, model: Any, gateway: ToolGateway, grant: CapabilityGrant,
        project_data: Mapping[str, Any], dialect: str, max_tables: int = 8,
        context_tokens: int = 6000,
    ) -> None:
        if type(max_tables) is not int or not 1 <= max_tables <= 16:
            raise ValueError("max_tables must be between 1 and 16")
        self._model = model
        self._gateway = gateway
        self._grant = grant
        self._project_data = dict(project_data)
        self._dialect = dialect
        self._max_tables = max_tables
        self._context_tokens = context_tokens
        self._planner: Any = None
        self._snapshot: ContextSnapshot | None = None
        self._run_id: str | None = None

    def plan(self, request: InvestigationRequest) -> InvestigationProgram:
        raise RuntimeError("contextual planning requires graph-controlled execution")

    def plan_controlled(
        self, request: InvestigationRequest, *, before_model_call: Callable[[], None],
        before_tool_call: Callable[[], None], snapshot_sink: Callable[[ContextSnapshot], None],
        state_provider: Callable[[], AgentRunState], cancellation_token=None,
        feedback: str | None = None,
    ) -> InvestigationProgram:
        from .model_planner import ModelInvestigationPlanner
        from .project_context import ProjectContextAssembler

        if self._run_id is not None and self._run_id != request.run_id:
            raise ValueError("a contextual planner cannot be shared between runs")
        self._run_id = request.run_id
        if request.project_id != self._grant.project_id:
            raise PermissionError("planner project mismatch")
        if self._planner is None:
            def catalog(operation: str, **args: Any) -> Mapping[str, Any]:
                before_tool_call()
                suffix = str(args.get("table") or "list")
                observation = self._gateway.execute(
                    ToolRequest(
                        project_id=request.project_id, run_id=request.run_id,
                        action_id=f"context-{operation}-{suffix}", tool_name="catalog",
                        args={"operation": operation, **args},
                        idempotency_key=f"{request.run_id}:context:{operation}:{suffix}",
                    ), grant=self._grant, cancellation_token=cancellation_token,
                )
                if not observation.ok:
                    raise RuntimeError("authorized metadata discovery failed")
                return observation.data

            listed = catalog("list_tables")
            names = listed.get("tables", ())
            if not isinstance(names, (tuple, list)) or not all(isinstance(name, str) for name in names):
                raise ValueError("invalid catalog result")
            words = set(re.findall(r"\w+", request.objective.lower()))
            selected = sorted(names, key=lambda name: (
                -sum(word in name.lower() for word in words), name,
            ))[:self._max_tables]
            schema = [catalog("describe_table", table=name, metadata_only=True)["table"] for name in selected]
            business = self._project_data.get("business_instructions", ())
            if isinstance(business, str):
                business = (business,)
            if not isinstance(business, (list, tuple)):
                business = ()
            snapshot = ProjectContextAssembler().build(
                authorized_project_id=request.project_id, objective=request.objective,
                catalog=names, schema=schema,
                relations=self._items("relations"), quality=self._items("quality"),
                metrics=self._items("metrics"),
                business_instructions=tuple(business) + (f"SQL dialect: {self._dialect}",),
                source_provenance={"catalog": "authorized-database-catalog"},
            )
            snapshot_sink(snapshot)
            self._snapshot = snapshot
            compiled = ContextCompiler(snapshot).compile(
                state=state_provider(), node=NodeKind.PLAN, token_budget=self._context_tokens,
            )
            self._planner = ModelInvestigationPlanner(self._model, context=compiled, dialect=self._dialect)
        overview = self._database_overview_program(request)
        if overview is not None:
            return overview
        return self._planner.plan_controlled(
            request, before_model_call=before_model_call,
            cancellation_token=cancellation_token, feedback=feedback,
            context=ContextCompiler(self._snapshot).compile(
                state=state_provider(), node=NodeKind.PLAN, token_budget=self._context_tokens,
            ),
        )

    def _items(self, name: str) -> tuple[Mapping[str, Any], ...]:
        values = self._project_data.get(name, ())
        if not isinstance(values, (tuple, list)):
            return ()
        return tuple(value for value in values[:64] if isinstance(value, Mapping))

    def _database_overview_program(
        self, request: InvestigationRequest,
    ) -> InvestigationProgram | None:
        """Return a verified metadata plan for common database-overview requests.

        These requests ask about the catalog itself rather than a business
        metric.  Keeping this plan deterministic avoids spending model retries
        on a response shape that deliberately requires numeric SQL evidence.
        """
        objective = request.objective.lower()
        patterns = (
            r"数据库.{0,8}(情况|概览|现状|概况|总结)",
            r"(总结|介绍|查看|了解).{0,8}数据库",
            r"(有哪些|多少).{0,4}(表|数据表)",
            r"(表结构|库表结构|数据源概览)",
            r"database\s+(overview|summary|status)",
            r"summari[sz]e.{0,24}database",
            r"what\s+tables",
            r"schema\s+overview",
        )
        if not any(re.search(pattern, objective) for pattern in patterns):
            return None

        dialect = self._dialect.strip().lower()
        if dialect == "sqlite":
            primary_sql = (
                "SELECT 'table_count' AS claim_key, COUNT(*) AS claim_value "
                "FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
            independent_sql = (
                "SELECT 'table_count' AS claim_key, "
                "COALESCE(SUM(CASE WHEN type = 'table' AND name NOT LIKE 'sqlite_%' "
                "THEN 1 ELSE 0 END), 0) AS claim_value FROM sqlite_master"
            )
        elif dialect == "mysql":
            primary_sql = (
                "SELECT 'table_count' AS claim_key, COUNT(*) AS claim_value "
                "FROM information_schema.tables WHERE table_schema = DATABASE() "
                "AND table_type = 'BASE TABLE'"
            )
            independent_sql = (
                "SELECT 'table_count' AS claim_key, "
                "COALESCE(SUM(CASE WHEN table_type = 'BASE TABLE' THEN 1 ELSE 0 END), 0) "
                "AS claim_value FROM information_schema.tables WHERE table_schema = DATABASE()"
            )
        elif dialect in {"postgres", "postgresql", "duckdb"}:
            primary_sql = (
                "SELECT 'table_count' AS claim_key, COUNT(*) AS claim_value "
                "FROM information_schema.tables WHERE table_schema = current_schema() "
                "AND table_type = 'BASE TABLE'"
            )
            independent_sql = (
                "SELECT 'table_count' AS claim_key, "
                "COALESCE(SUM(CASE WHEN table_type = 'BASE TABLE' THEN 1 ELSE 0 END), 0) "
                "AS claim_value FROM information_schema.tables "
                "WHERE table_schema = current_schema()"
            )
        else:
            return None

        primary_id = "database-overview-primary"
        independent_id = "database-overview-independent"
        return InvestigationProgram(
            plan=(
                PlanStep("database-overview", "Count the authorized database tables."),
                PlanStep("database-overview-cross-check", "Cross-check the catalog count independently."),
                PlanStep("database-overview-verify", "Verify both metadata results agree."),
            ),
            hypotheses=(
                Hypothesis("database-overview-consistency", "Independent catalog counts should agree."),
            ),
            explore_actions=(),
            execute_actions=(
                ToolIntent(
                    primary_id, "execute_read_sql", "Count visible base tables.", "read_sql",
                    {"sql": primary_sql, "limit": 10}, f"{request.run_id}:{primary_id}",
                ),
                ToolIntent(
                    independent_id, "execute_read_sql", "Cross-check visible base tables.", "read_sql",
                    {"sql": independent_sql, "limit": 10}, f"{request.run_id}:{independent_id}",
                ),
            ),
            repair_actions=(),
            claims=(
                ClaimDraft(
                    claim_id="database-table-count",
                    statement="{claim_key}: {claim_value}",
                    evidence_action_ids=(primary_id,),
                    definition="Number of visible base tables in the authorized database schema.",
                    value_key="claim_value",
                    key_number=True,
                    independent_evidence_action_ids=(independent_id,),
                ),
            ),
            response="",
        )
