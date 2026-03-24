"""
会话管理路由
GET/POST /api/sessions
DELETE/PATCH /api/sessions/{session_id}
"""
from fastapi import APIRouter, Depends, HTTPException

from src.api.deps import get_opsmind_core
from src.api.schemas import (
    ClearSessionMessagesResponse,
    ClearFileResponse,
    CreateSessionRequest,
    CreateSessionResponse,
    DeleteSessionResponse,
    MessageItem,
    MessagesResponse,
    RenameSessionRequest,
    RenameSessionResponse,
    SessionInfo,
    SessionListResponse,
    TableConfigRequest,
)
from src.main_workflow import OpsMindCore
from src.utils.chat_assets import (
    normalize_chart_items,
    normalize_table_items,
    normalize_tool_items,
)

router = APIRouter()


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(core: OpsMindCore = Depends(get_opsmind_core)):
    raw = core.list_sessions()
    sessions = [
        SessionInfo(
            id=s["session_id"],
            name=s["title"],
            created_at=s["created_at"],
            has_file=s.get("file_path") is not None,
        )
        for s in raw
    ]
    return SessionListResponse(sessions=sessions)


@router.post("/sessions", response_model=CreateSessionResponse)
def create_session(
    body: CreateSessionRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    session_id = core.create_session(body.name)
    return CreateSessionResponse(session_id=session_id, name=body.name)


@router.delete("/sessions/{session_id}", response_model=DeleteSessionResponse)
def delete_session(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    success = core.delete_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return DeleteSessionResponse(success=True)


@router.get("/sessions/{session_id}/messages", response_model=MessagesResponse)
def get_messages(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    raw = core.context_manager.get_messages(session_id)
    if raw is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    messages = []
    for message in raw:
        metadata = message.get("metadata") or {}
        messages.append(MessageItem(
            **message,
            logic=metadata.get("logic"),
            domain=metadata.get("domain"),
            charts=normalize_chart_items(metadata.get("charts")),
            tables=normalize_table_items(metadata.get("tables")),
            tools=normalize_tool_items(metadata.get("tools"), metadata.get("tool_calls")),
        ))
    return MessagesResponse(session_id=session_id, messages=messages)


@router.delete("/sessions/{session_id}/messages", response_model=ClearSessionMessagesResponse)
def clear_session_messages(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    success = core.clear_session(session_id)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return ClearSessionMessagesResponse(success=True)


@router.delete("/sessions/{session_id}/file", response_model=ClearFileResponse)
def clear_session_file(
    session_id: str,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    """清除会话关联的上传文件（不删除文件本身，只解除绑定）。"""
    core.clear_uploaded_file(session_id)
    return ClearFileResponse(success=True)


@router.patch("/sessions/{session_id}/table-config")
def set_table_config(
    session_id: str,
    body: TableConfigRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    """存储用户确认的宽表转换配置（melt config）到 session metadata。"""
    session = core.context_manager.db.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    meta = session.get("metadata") or {}
    meta["table_config"] = body.config
    core.context_manager.db.update_session(session_id, metadata=meta)
    return {"success": True, "config": body.config}


@router.patch("/sessions/{session_id}", response_model=RenameSessionResponse)
def rename_session(
    session_id: str,
    body: RenameSessionRequest,
    core: OpsMindCore = Depends(get_opsmind_core),
):
    success = core.context_manager.db.update_session(session_id, title=body.name)
    if not success:
        raise HTTPException(status_code=404, detail="会话不存在")
    return RenameSessionResponse(success=True)
