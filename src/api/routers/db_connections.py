"""
Session 级数据库连接配置路由。
"""

from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import DBConnectionCreate, DBConnectionInfo, DBTestResponse
from src.main_workflow import OpsMindCore

router = APIRouter()


def _model_to_dict(model: DBConnectionCreate) -> dict:
    return model.model_dump() if hasattr(model, "model_dump") else model.dict()


def _http_status_for_value_error(exc: ValueError) -> int:
    return 404 if "会话不存在" in str(exc) else 400


@router.post("/sessions/{session_id}/db-connection", response_model=DBConnectionInfo)
def set_db_connection(
    session_id: str,
    body: DBConnectionCreate,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    try:
        payload = core.set_db_connection(session_id, _model_to_dict(body), user_id=current_user["id"])
    except ValueError as exc:
        raise HTTPException(status_code=_http_status_for_value_error(exc), detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return DBConnectionInfo(**payload)


@router.get(
    "/sessions/{session_id}/db-connection",
    response_model=Optional[DBConnectionInfo],
)
def get_db_connection(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    try:
        payload = core.get_db_connection_info(session_id, user_id=current_user["id"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if payload is None:
        return None
    return DBConnectionInfo(**payload)


@router.delete("/sessions/{session_id}/db-connection")
def remove_db_connection(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    try:
        success = core.remove_db_connection(session_id, user_id=current_user["id"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"success": success}


@router.post("/sessions/{session_id}/db-connection/test", response_model=DBTestResponse)
def test_db_connection(
    session_id: str,
    body: Optional[DBConnectionCreate] = Body(default=None),
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    try:
        if body is None:
            payload = core.test_session_db_connection(session_id, user_id=current_user["id"])
        else:
            payload = core.test_db_connection(_model_to_dict(body))
    except ValueError as exc:
        raise HTTPException(status_code=_http_status_for_value_error(exc), detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return DBTestResponse(**payload)
