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


def _build_connection_info_from_config(config: Dict[str, Any]) -> DBConnectionInfo:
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


def _build_connection_info(session: Dict[str, Any]) -> DBConnectionInfo:
    return _build_connection_info_from_config(session.get("db_config") or {})


def _effective_config_for_session(
    core: OpsMindCore,
    session: Dict[str, Any],
    user_id: str,
) -> Dict[str, Any]:
    """Resolve a linked Data Project before consulting legacy session fields."""
    if session.get("project_id"):
        from src.services.data_project import DataProjectService

        source = DataProjectService(core.context_manager.db).resolve_session_context(
            session["session_id"], user_id,
        )
        return dict(source.get("db_config") or {}) if source else {}
    return dict(session.get("db_config") or {})


# ─────────────────────────────────────────────────────────────────────────────
# 复用入口（任务方案 v3 T1.2）：
# 把 "验证连接 + 持久化到 sessions.db_config + 切换到 db 模式" 抽出来，
# 让 attach-dataspace 直接 import 复用，不通过 HTTP / Depends。
# 注意：不修改 save_connection endpoint 本身的签名。
# ─────────────────────────────────────────────────────────────────────────────


def persist_db_connection_for_session(
    core: OpsMindCore,
    session_id: str,
    user_id: str,
    config: Dict[str, Any],
    *,
    extra_metadata: "Dict[str, Any] | None" = None,
) -> DBConnectionInfo:
    """验证 db_config → 写入 session（含可选附带 metadata）→ 返回脱敏 ConnectionInfo。

    任何 attach-dataspace / save_connection 类入口都应走此 helper，
    保证 "验证 + 切换 db 模式 + 旧 connector 失效" 的原子性与一致行为。

    Args:
      extra_metadata: 一并合并写入 sessions.metadata 的字段（如 dataspace_id）。
                      传 None 时不动 metadata。
    """
    session = _session_or_404(core, session_id, user_id)

    # 旧连接器若存在，主动 invalidate（避免连接池脏读）
    try:
        old_cfg = _effective_config_for_session(core, session, user_id)
    except ValueError:
        old_cfg = session.get("db_config") or {}
    if isinstance(old_cfg, dict) and old_cfg.get("dialect"):
        try:
            invalidate_connector(old_cfg)
        except Exception:  # noqa: BLE001
            logger.debug("[persist_db_connection] invalidate old failed", exc_info=True)

    # 立即验证连接可用 + 抓 table_count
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
            logger.warning("[persist_db_connection] list_tables failed: %s", exc)

    stored = dict(config)
    stored["table_count"] = len(tables)

    # Legacy endpoint compatibility: the persistent source belongs to a
    # project.  The session only keeps its mode and project reference.
    from src.services.data_project import DataProjectService
    DataProjectService(core.context_manager.db).adopt_legacy_database_session(
        session_id, user_id=user_id, config=stored, table_count=len(tables),
    )
    update_kwargs: Dict[str, Any] = {"db_config": None, "session_mode": "db"}
    if extra_metadata is not None:
        merged_meta = dict(session.get("metadata") or {})
        merged_meta.update(extra_metadata)
        update_kwargs["metadata"] = merged_meta

    ok = core.context_manager.db.update_session(
        session_id, user_id=user_id, **update_kwargs,
    )
    if not ok:
        raise HTTPException(status_code=500, detail="保存连接失败")

    return _build_connection_info_from_config(stored)


def clear_db_connection_for_session(
    core: OpsMindCore,
    session_id: str,
    user_id: str,
    *,
    metadata_keys_to_clear: "list[str] | None" = None,
) -> None:
    """断开连接 + 切回 file 模式 + 可选清掉 metadata 里的字段（如 dataspace_id）。

    与 disconnect endpoint 同行为，但供其他模块（attach-dataspace 解绑场景）复用。
    """
    session = _session_or_404(core, session_id, user_id)
    config = session.get("db_config") or {}
    if isinstance(config, dict) and config.get("dialect"):
        try:
            invalidate_connector(config)
        except Exception:  # noqa: BLE001
            logger.debug("[clear_db_connection] invalidate failed", exc_info=True)

    # Do not delete a shared project's source.  Disconnecting the legacy
    # session simply removes that session's reference.
    update_kwargs: Dict[str, Any] = {"db_config": None, "session_mode": "file"}
    if session.get("project_id"):
        update_kwargs["project_id"] = None
    if metadata_keys_to_clear:
        meta = dict(session.get("metadata") or {})
        for k in metadata_keys_to_clear:
            meta.pop(k, None)
        update_kwargs["metadata"] = meta

    core.context_manager.db.update_session(
        session_id, user_id=user_id, **update_kwargs,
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
    config = body.config.model_dump(exclude_none=True)
    return persist_db_connection_for_session(
        core, session_id, current_user["id"], config,
    )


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
    try:
        return _build_connection_info_from_config(
            _effective_config_for_session(core, session, current_user["id"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
    clear_db_connection_for_session(core, session_id, current_user["id"])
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
    try:
        config = _effective_config_for_session(core, session, current_user["id"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    try:
        config = _effective_config_for_session(core, session, current_user["id"])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if target == "db" and not config.get("dialect"):
        raise HTTPException(status_code=400, detail="切换到 db 模式前请先配置数据库连接")
    core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        session_mode=target,
    )
    return SessionModeResponse(success=True, mode=target)
