"""
依赖注入：OpsMindCore 单例
"""

from fastapi import Depends, HTTPException, Request, status

from src.main_workflow import OpsMindCore, get_core
from src.runtime import QueryRuntime, get_or_create_query_runtime
from src.utils.llm_timeouts import API_REQUEST_TIMEOUT_SECONDS


def get_opsmind_core() -> OpsMindCore:
    """返回全局 OpsMindCore 单例，避免每次请求重建。"""
    return get_core()


def get_query_runtime(
    core: OpsMindCore = Depends(get_opsmind_core),
) -> QueryRuntime:
    """Return the process runtime associated with the injected Core instance."""
    return get_or_create_query_runtime(
        core,
        timeout_seconds=API_REQUEST_TIMEOUT_SECONDS,
    )


def get_task_service(request: Request):
    """Return the Agent Mode service initialized with this FastAPI application."""
    service = getattr(request.app.state, "task_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent Mode 当前未启用",
        )
    return service
