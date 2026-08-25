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
            executor = LegacyQueryExecutor(scope_factory=core.create_query_scope)
            runtime_mode = os.getenv("OPSMIND_AGENT_RUNTIME", "legacy").strip().lower()
            if runtime_mode not in {"legacy", "harness"}:
                raise ValueError("OPSMIND_AGENT_RUNTIME must be 'legacy' or 'harness'")
            if runtime_mode == "harness":
                from src.agent_harness.persistence import SQLiteRunStore
                from src.agent_harness.runtime_executor import InvestigationQueryExecutor

                configured_path = os.getenv("OPSMIND_HARNESS_RUN_STORE", "").strip()
                if configured_path:
                    run_store_path = Path(configured_path).expanduser()
                else:
                    application_db = Path(core.context_manager.db.db_path)
                    run_store_path = application_db.parent / "harness_runs.db"
                executor = InvestigationQueryExecutor(
                    executor,
                    run_store=SQLiteRunStore(run_store_path),
                )
            runtime = QueryRuntime(
                authorize=DatabaseSessionAuthorizer(core.context_manager.db),
                executor=executor,
                timeout_seconds=timeout_seconds,
            )
            core._query_runtime = runtime
    return runtime
