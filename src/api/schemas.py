"""
FastAPI 数据模型定义
所有请求/响应的 Pydantic 模型
"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    version: str


# ── 会话管理 ────────────────────────────────────────────────────────────────

class SessionInfo(BaseModel):
    id: str
    name: str
    created_at: str
    has_file: bool


class SessionListResponse(BaseModel):
    sessions: List[SessionInfo]


class CreateSessionRequest(BaseModel):
    name: Optional[str] = "新对话"


class CreateSessionResponse(BaseModel):
    session_id: str
    name: str


class DeleteSessionResponse(BaseModel):
    success: bool


class RenameSessionRequest(BaseModel):
    name: str


class RenameSessionResponse(BaseModel):
    success: bool


# ── 文件上传 ────────────────────────────────────────────────────────────────

class UploadResponse(BaseModel):
    success: bool
    filename: str
    rows: int
    columns: int
    preview: List[Dict[str, Any]]


# ── 流式对话 ────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    session_id: str
    query: str
