"""
数据库连接管理路由（Role A — 数据仓库模式的接入层）。

端点清单：
  POST   /api/db/test                                   ← 无状态连接测试
  POST   /api/sessions/{session_id}/db-connection       ← 保存连接并打开会话 DB 模式
  GET    /api/sessions/{session_id}/db-connection       ← 查看当前连接（脱敏）
  DELETE /api/sessions/{session_id}/db-connection       ← 断开并切回 file 模式
  GET    /api/sessions/{session_id}/db-schema           ← 拉取 schema_context
  PATCH  /api/sessions/{session_id}/mode                ← 手动切换 file/db 模式
"""
from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    DBConnectionInfo,
    DBConnectionSaveRequest,
    DBConnectionTestRequest,
    DBConnectionTestResponse,
    DBSchemaResponse,
    SessionModeResponse,
    SessionModeUpdateRequest,
)
from src.main_workflow import OpsMindCore
from src.services.db_engine import (
    SchemaInspector,
    get_or_create_connector,
    invalidate_connector,
    sanitize_db_config,
    scoped_connector,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _require_db_connect():
    from src.services.guardrails import check_feature
    if not check_feature("enable_db_connect"):
        raise HTTPException(status_code=403, detail="数据库连接功能已关闭")


def _session_or_404(core: OpsMindCore, session_id: str, user_id: str) -> Dict[str, Any]:
    session = core.context_manager.db.get_session(session_id, user_id=user_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return session


def _build_connection_info(session: Dict[str, Any]) -> DBConnectionInfo:
    config = session.get("db_config") or {}
    if not isinstance(config, dict) or not config.get("dialect"):
        return DBConnectionInfo(connected=False)
    safe = sanitize_db_config(config)
    return DBConnectionInfo(
        connected=True,
        display_name=config.get("display_name"),
        dialect=config.get("dialect"),
        database=config.get("database"),
        host=config.get("host"),
        port=config.get("port"),
        user=config.get("user"),
        file=config.get("file"),
        password_set=bool(safe.get("password_set")),
        table_count=config.get("table_count"),
    )


# ─────────────────────────────────────────────────────────────────────────────
# POST /db/test  ← 无状态
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/db/test", response_model=DBConnectionTestResponse)
def test_connection(
    body: DBConnectionTestRequest,
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    config = body.config.model_dump(exclude_none=True)
    try:
        with scoped_connector(config) as connector:
            result = connector.test_connection()
            if not result.get("success"):
                return DBConnectionTestResponse(success=False, error=result.get("error"))
            tables = []
            try:
                tables = connector.list_tables()[:50]
            except Exception as exc:  # noqa: BLE001
                logger.warning("[db_test] list_tables failed: %s", exc)
            return DBConnectionTestResponse(
                success=True,
                dialect=result.get("dialect"),
                elapsed_ms=result.get("elapsed_ms"),
                tables=tables,
            )
    except Exception as exc:  # noqa: BLE001
        return DBConnectionTestResponse(success=False, error=str(exc))


# ─────────────────────────────────────────────────────────────────────────────
# POST /sessions/{sid}/db-connection  ← 绑定连接 + 开启 DB 模式
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/sessions/{session_id}/db-connection", response_model=DBConnectionInfo)
def save_connection(
    session_id: str,
    body: DBConnectionSaveRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    _session_or_404(core, session_id, current_user["id"])
    config = body.config.model_dump(exclude_none=True)

    # 立即验证连接可用
    with scoped_connector(config) as connector:
        check = connector.test_connection()
        if not check.get("success"):
            raise HTTPException(
                status_code=400,
                detail=f"连接失败: {check.get('error') or '未知错误'}",
            )
        try:
            tables = connector.list_tables()
        except Exception as exc:  # noqa: BLE001
            tables = []
            logger.warning("[save_connection] list_tables failed: %s", exc)

    stored = dict(config)
    stored["table_count"] = len(tables)

    ok = core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        db_config=stored,
        session_mode="db",
    )
    if not ok:
        raise HTTPException(status_code=500, detail="保存连接失败")

    session = core.context_manager.db.get_session(session_id, user_id=current_user["id"]) or {}
    return _build_connection_info(session)


# ─────────────────────────────────────────────────────────────────────────────
# GET /sessions/{sid}/db-connection  ← 查看（脱敏）
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/sessions/{session_id}/db-connection", response_model=DBConnectionInfo)
def get_connection(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    session = _session_or_404(core, session_id, current_user["id"])
    return _build_connection_info(session)


# ─────────────────────────────────────────────────────────────────────────────
# DELETE /sessions/{sid}/db-connection  ← 断开并切回 file 模式
# ─────────────────────────────────────────────────────────────────────────────


@router.delete("/sessions/{session_id}/db-connection", response_model=SessionModeResponse)
def disconnect(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    session = _session_or_404(core, session_id, current_user["id"])
    config = session.get("db_config") or {}
    if isinstance(config, dict) and config.get("dialect"):
        try:
            invalidate_connector(config)
        except Exception:  # noqa: BLE001
            logger.debug("[disconnect] invalidate_connector failed", exc_info=True)

    core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        db_config=None,
        session_mode="file",
    )
    return SessionModeResponse(success=True, mode="file")


# ─────────────────────────────────────────────────────────────────────────────
# GET /sessions/{sid}/db-schema
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/sessions/{session_id}/db-schema", response_model=DBSchemaResponse)
def get_schema(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    session = _session_or_404(core, session_id, current_user["id"])
    config = session.get("db_config") or {}
    if not isinstance(config, dict) or not config.get("dialect"):
        raise HTTPException(status_code=400, detail="会话尚未绑定数据库连接")

    try:
        connector = get_or_create_connector(config)
        inspector = SchemaInspector(connector)
        context = inspector.build_context()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[get_schema] 构造 schema 失败: %s", exc)
        raise HTTPException(status_code=500, detail=f"拉取 schema 失败: {exc}") from exc

    return DBSchemaResponse(**context)


# ─────────────────────────────────────────────────────────────────────────────
# PATCH /sessions/{sid}/mode
# ─────────────────────────────────────────────────────────────────────────────


@router.patch("/sessions/{session_id}/mode", response_model=SessionModeResponse)
def set_mode(
    session_id: str,
    body: SessionModeUpdateRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
    _=Depends(_require_db_connect),
):
    session = _session_or_404(core, session_id, current_user["id"])
    target = body.mode
    if target == "db" and not (session.get("db_config") or {}).get("dialect"):
        raise HTTPException(status_code=400, detail="切换到 db 模式前请先配置数据库连接")
    core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        session_mode=target,
    )
    return SessionModeResponse(success=True, mode=target)
