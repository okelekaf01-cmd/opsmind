"""Compatibility executor for the existing synchronous OpsMindCore workflow."""

from __future__ import annotations

import inspect
import logging
import threading
from collections.abc import Callable, Mapping
from typing import Any, Protocol

from .query_runtime import QueryRequest, RunContext


_LEGACY_EXECUTION_GATE = threading.Lock()
logger = logging.getLogger(__name__)


class LegacyCore(Protocol):
    def _process_query_legacy(
        self,
        query: str,
        session_id: str | None = None,
        status_callback=None,
        user_id: str | None = None,
        model_preset: str = "fast",
        cancel_event=None,
    ) -> dict[str, Any]: ...


class LegacyQueryExecutor:
    def __init__(
        self,
        core: LegacyCore | None = None,
        *,
        scope_factory: Callable[[], LegacyCore] | None = None,
    ) -> None:
        if (core is None) == (scope_factory is None):
            raise ValueError("provide exactly one of core or scope_factory")
        self._core = core
        self._scope_factory = scope_factory
        self._scope_factory_accepts_context = bool(
            scope_factory is not None
            and inspect.signature(scope_factory).parameters
        )

    def execute(
        self,
        request: QueryRequest,
        context: RunContext,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> Mapping[str, Any]:
        if self._scope_factory is not None:
            core = (
                self._scope_factory(context)
                if self._scope_factory_accepts_context
                else self._scope_factory()
            )
            try:
                return self._execute_core(
                    core,
                    request,
                    context,
                    emit,
                )
            finally:
                close_scope = getattr(core, "close_query_scope", None)
                if callable(close_scope):
                    try:
                        close_scope()
                    except Exception:  # noqa: BLE001
                        logger.warning("query scope cleanup failed", exc_info=True)

        while not _LEGACY_EXECUTION_GATE.acquire(timeout=0.1):
            if context.cancellation_token.is_set():
                return {"status": "error", "error": "查询已取消"}
        try:
            if context.cancellation_token.is_set():
                return {"status": "error", "error": "查询已取消"}
            return self._execute_core(
                self._core,
                request,
                context,
                emit,
            )
        finally:
            _LEGACY_EXECUTION_GATE.release()

    @staticmethod
    def _execute_core(
        core: LegacyCore,
        request: QueryRequest,
        context: RunContext,
        emit: Callable[[str, Mapping[str, Any]], None],
    ) -> Mapping[str, Any]:
        if context.cancellation_token.is_set():
            return {"status": "error", "error": "查询已取消"}
        return core._process_query_legacy(
            query=request.query,
            session_id=request.session_id,
            status_callback=emit,
            user_id=request.principal.subject,
            model_preset=request.model_preset,
            cancel_event=context.cancellation_token,
        )
