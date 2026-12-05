"""Process-level QueryRuntime construction shared by all adapters."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

from .legacy_executor import LegacyQueryExecutor
from .query_runtime import QueryRuntime
from .session_authorizer import DatabaseSessionAuthorizer


_RUNTIME_INIT_LOCK = threading.Lock()


def get_or_create_query_runtime(
    core: Any,
    *,
    timeout_seconds: float | None = None,
) -> QueryRuntime:
    """Return the one in-process Runtime associated with an application Core."""
    runtime = getattr(core, "_query_runtime", None)
    if runtime is not None:
        return runtime

    with _RUNTIME_INIT_LOCK:
        runtime = getattr(core, "_query_runtime", None)
        if runtime is None:
            legacy_executor = LegacyQueryExecutor(scope_factory=core.create_query_scope)
            runtime_mode = os.getenv("OPSMIND_AGENT_RUNTIME", "legacy").strip().lower()
            if runtime_mode not in {"legacy", "harness"}:
                raise ValueError("OPSMIND_AGENT_RUNTIME must be 'legacy' or 'harness'")
            from src.agent_harness.runtime_executor import InvestigationQueryExecutor

            executor = InvestigationQueryExecutor(
                legacy_executor,
                harness_enabled=runtime_mode == "harness",
                strict_investigations=True,
            )
            if runtime_mode == "harness":
                from src.agent_harness.persistence import SQLiteRunStore
                from src.agent_harness.planning_model import configured_planning_model

                configured_path = os.getenv("OPSMIND_HARNESS_RUN_STORE", "").strip()
                if configured_path:
                    run_store_path = Path(configured_path).expanduser()
                else:
                    application_db = Path(core.context_manager.db.db_path)
                    run_store_path = application_db.parent / "harness_runs.db"
                executor = InvestigationQueryExecutor(
                    legacy_executor,
                    run_store=SQLiteRunStore(run_store_path),
                    model_factory=configured_planning_model,
                    harness_enabled=True,
                    strict_investigations=True,
                )
            from src.runtime.analytics_executor import AnalyticsQueryExecutor
            from src.services.analytics_workspace import get_analytics_workspace
            executor = AnalyticsQueryExecutor(executor, get_analytics_workspace(core))
            from src.runtime.workspace_executor import WorkspaceQueryExecutor
            from src.services.analyst_workspace import get_analyst_workspace
            executor = WorkspaceQueryExecutor(executor, get_analyst_workspace(core))
            from src.runtime.collaboration_executor import CollaborationQueryExecutor
            executor = CollaborationQueryExecutor(executor, get_analyst_workspace(core).collaboration)
            runtime = QueryRuntime(
                authorize=DatabaseSessionAuthorizer(core.context_manager.db),
                executor=executor,
                timeout_seconds=timeout_seconds,
            )
            core._query_runtime = runtime
    return runtime
