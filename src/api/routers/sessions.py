"""
会话管理路由
GET/POST /api/sessions
DELETE/PATCH /api/sessions/{session_id}
"""
from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    ClearSessionMessagesResponse,
    ClearFileResponse,
    CreateSessionRequest,
    CreateSessionResponse,
    DeleteSessionResponse,
    MessageItem,
    MessagesResponse,
    PreprocessFixRequest,
    PreprocessFixResponse,
    RenameSessionRequest,
    RenameSessionResponse,
    SessionAttachDataspaceRequest,
    SessionAttachDataspaceResponse,
    SessionInfo,
    SessionListResponse,
    TableConfigRequest,
)
from src.main_workflow import OpsMindCore
from src.utils.chat_assets import (
    normalize_chart_items,
    normalize_response_blocks,
    normalize_table_items,
    normalize_tool_items,
)

router = APIRouter()


def _normalize_preprocessing_issues(payload):
    if not isinstance(payload, dict):
        return payload

    normalized = {
        "auto_applied": [],
        "ask_issues": [],
        "inform_issues": [],
    }
    for bucket in ("auto_applied", "ask_issues", "inform_issues"):
        for raw_issue in payload.get(bucket, []) or []:
            if not isinstance(raw_issue, dict):
                continue
            issue_type = raw_issue.get("issue_type") or raw_issue.get("type")
            params = raw_issue.get("params")
            if params is None:
                params = raw_issue.get("fix_params")
            confidence = raw_issue.get("confidence")
            if confidence is None:
                confidence = raw_issue.get("llm_confidence", 0.0)
            user_message = (
                raw_issue.get("user_message")
                or raw_issue.get("suggestion_text")
                or raw_issue.get("summary")
                or ""
            )
            if issue_type:
                normalized[bucket].append({
                    "issue_type": str(issue_type),
                    "user_message": str(user_message or "").strip(),
                    "params": dict(params or {}),
                    "confidence": float(confidence or 0.0),
                })

    if "requires_confirmation" in payload:
        normalized["requires_confirmation"] = bool(payload.get("requires_confirmation"))
    return normalized


def _normalize_db_query_export(payload):
    if not isinstance(payload, dict):
        return payload

    normalized = {
        "mode": str(payload.get("mode") or ""),
        "filename": str(payload.get("filename") or ""),
        "total_rows": int(payload.get("total_rows") or 0),
        "columns": [str(column) for column in payload.get("columns", []) or []],
        "preview_rows": [
            row for row in payload.get("preview_rows", []) or []
            if isinstance(row, dict)
        ],
        "message": str(payload.get("message") or "").strip(),
    }
    if payload.get("file_path"):
        normalized["file_path"] = str(payload.get("file_path"))
    return normalized


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    raw = core.list_sessions(user_id=current_user["id"])
    sessions = [
        SessionInfo(
            id=s["session_id"],
            name=s["title"],
            created_at=s["created_at"],
            has_file=s.get("file_path") is not None,
            project_id=s.get("project_id"),
        )
        for s in raw
    ]
    return SessionListResponse(sessions=sessions)


@router.post("/sessions", response_model=CreateSessionResponse)
def create_session(
    body: CreateSessionRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    session_id = core.create_session(body.name, user_id=current_user["id"])
    return CreateSessionResponse(session_id=session_id, name=body.name, project_id=None)


@router.delete("/sessions/{session_id}", response_model=DeleteSessionResponse)
def delete_session(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    success = core.delete_session(session_id, user_id=current_user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    # 同步清理 session workspace 目录（含 LLM 写入的 parquet 等中间文件）
    try:
        from src.services import workspace_manager
        workspace_manager.cleanup_session(session_id)
    except Exception as _ws_exc:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "[session.delete] workspace cleanup 失败 (session=%s): %s", session_id, _ws_exc,
        )
    return DeleteSessionResponse(success=True)


@router.get("/sessions/{session_id}/messages", response_model=MessagesResponse)
def get_messages(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    if core.context_manager.db.get_session(session_id, user_id=current_user["id"]) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    raw = core.context_manager.get_messages(session_id)
    messages = []
    for message in raw:
        metadata = message.get("metadata") or {}
        charts = normalize_chart_items(metadata.get("charts"))
        tables = normalize_table_items(metadata.get("tables"))
        messages.append(MessageItem(
            **message,
            logic=metadata.get("logic"),
            domain=metadata.get("domain"),
            charts=charts,
            tables=tables,
            tools=normalize_tool_items(metadata.get("tools"), metadata.get("tool_calls")),
            agentTrace=metadata.get("agent_trace"),
            response_blocks=normalize_response_blocks(
                metadata.get("response_blocks"),
                content=message.get("content") or "",
                charts=charts,
                tables=tables,
            ),
            preprocessingIssues=_normalize_preprocessing_issues(metadata.get("preprocessing_issues")),
            dbQueryExport=_normalize_db_query_export(metadata.get("db_query_export")),
        ))
    return MessagesResponse(session_id=session_id, messages=messages)


@router.delete("/sessions/{session_id}/messages", response_model=ClearSessionMessagesResponse)
def clear_session_messages(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    success = core.clear_session(session_id, user_id=current_user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return ClearSessionMessagesResponse(success=True)


@router.delete("/sessions/{session_id}/file", response_model=ClearFileResponse)
def clear_session_file(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """清除会话关联的上传文件（不删除文件本身，只解除绑定）。"""
    if core.context_manager.db.get_session(session_id, user_id=current_user["id"]) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    core.clear_uploaded_file(session_id, user_id=current_user["id"])
    return ClearFileResponse(success=True)


@router.patch("/sessions/{session_id}/table-config")
def set_table_config(
    session_id: str,
    body: TableConfigRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """存储用户确认的宽表转换配置（melt config）到 session metadata。"""
    session = core.context_manager.db.get_session(session_id, user_id=current_user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    meta = session.get("metadata") or {}
    meta["table_config"] = body.config
    core.context_manager.db.update_session(session_id, user_id=current_user["id"], metadata=meta)
    return {"success": True, "config": body.config}


@router.patch("/sessions/{session_id}/preprocess", response_model=PreprocessFixResponse)
def update_preprocess_fix(
    session_id: str,
    body: PreprocessFixRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    """
    更新会话级预处理修复配置。
    """
    if core.context_manager.db.get_session(session_id, user_id=current_user["id"]) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    result = core.update_preprocess_fix(session_id, body.issue_type, body.action, body.params)
    if result is False:
        raise HTTPException(status_code=404, detail="会话不存在")
    return PreprocessFixResponse(
        success=True,
        issue_type=body.issue_type,
        action=body.action,
        params=body.params,
    )


@router.patch("/sessions/{session_id}", response_model=RenameSessionResponse)
def rename_session(
    session_id: str,
    body: RenameSessionRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    success = core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        title=body.name,
    )
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return RenameSessionResponse(success=True)


# ─────────────────────────────────────────────────────────────────────────────
# POST /sessions/{id}/attach-dataspace（任务方案 v3 T3）
# 原子化激活 NL2SQL + KB 双链路：
#   1) 校验 dataspace 存在 + 跨用户拒
#   2) 拼出 db_config(dialect=duckdb, file=space.db_path) 复用 db_connection helper
#   3) 同事务把 dataspace_id 写入 sessions.metadata
# 传 dataspace_id=null 表示解绑（同时清掉 db_config + metadata.dataspace_id）
# ─────────────────────────────────────────────────────────────────────────────


@router.post(
    "/sessions/{session_id}/attach-dataspace",
    response_model=SessionAttachDataspaceResponse,
)
def attach_dataspace(
    session_id: str,
    body: SessionAttachDataspaceRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    # 延迟 import 避免循环依赖
    from src.api.routers.dataspaces import _registry, _space_or_404
    from src.api.routers.db_connections import clear_db_connection_for_session

    # 检验会话存在
    session = core.context_manager.db.get_session(session_id, user_id=current_user["id"])
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    # 解绑分支：dataspace_id=None
    if body.dataspace_id is None:
        clear_db_connection_for_session(
            core, session_id, current_user["id"],
            metadata_keys_to_clear=["dataspace_id"],
        )
        return SessionAttachDataspaceResponse(
            success=True,
            session_id=session_id,
            dataspace_id=None,
            db_connection=None,
        )

    # 绑定分支
    space = _space_or_404(body.dataspace_id, current_user["id"])
    if not space.db_path:
        raise HTTPException(
            status_code=400,
            detail="DataSpace 未绑定 db_path，无法挂载",
        )

    db_config = {
        "dialect": "duckdb",
        "file": space.db_path,
        "display_name": space.name,
    }
    # The compatibility endpoint now owns a project-backed source.  Validate
    # the DuckDB source first, then record only the session reference; do not
    # copy its physical path into the legacy session config.
    from src.services.data_project import DataProjectError, DataProjectService
    from src.services.db_engine import scoped_connector

    try:
        with scoped_connector(db_config) as connector:
            check = connector.test_connection()
            if not check.get("success"):
                raise HTTPException(
                    status_code=400,
                    detail=f"连接失败: {check.get('error') or '未知错误'}",
                )
            try:
                table_count = len(connector.list_tables())
            except Exception:
                table_count = None
        DataProjectService(core.context_manager.db).adopt_legacy_dataspace_session(
            session_id,
            user_id=current_user["id"],
            dataspace_id=space.id,
            table_count=table_count,
        )
    except DataProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    metadata = dict(session.get("metadata") or {})
    metadata["dataspace_id"] = space.id
    core.context_manager.db.update_session(
        session_id,
        user_id=current_user["id"],
        db_config=None,
        session_mode="db",
        metadata=metadata,
    )
    db_config["table_count"] = table_count
    from src.api.routers.db_connections import _build_connection_info_from_config
    info = _build_connection_info_from_config(db_config)

    return SessionAttachDataspaceResponse(
        success=True,
        session_id=session_id,
        dataspace_id=space.id,
        db_connection=info,
    )
