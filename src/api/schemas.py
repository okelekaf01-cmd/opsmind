"""
FastAPI 数据模型定义
所有请求/响应的 Pydantic 模型
"""
from typing import Any, Dict, List, Literal, Optional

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

class StructureInfo(BaseModel):
    """宽表结构检测结果"""
    needs_attention: bool
    format: str                            # "wide_year" | "wide_date" | "normal"
    year_cols: List[str]
    text_cols: List[str]
    nan_cols: List[str]
    unnamed_cols: List[str]
    inferred_names: Dict[str, str]
    suggested_config: Optional[Dict[str, Any]]


class UploadResponse(BaseModel):
    success: bool
    filename: str
    rows: int
    columns: int
    preview: List[Dict[str, Any]]
    structure: Optional[StructureInfo] = None


class TableConfigRequest(BaseModel):
    config: Optional[Dict[str, Any]]      # None = 保持原格式；否则为 melt config


class PreprocessFixRequest(BaseModel):
    issue_type: str
    action: str
    params: Optional[Dict[str, Any]] = None


class PreprocessFixResponse(BaseModel):
    success: bool
    issue_type: str
    action: str
    params: Optional[Dict[str, Any]] = None


class KnowledgeUploadResponse(BaseModel):
    success: bool
    filename: str
    chunks_added: int
    replaced_chunks_removed: int
    total_chunks: int
    collection: Optional[str] = None


class KnowledgeDocumentInfo(BaseModel):
    filename: str
    size_bytes: int
    updated_at: str


class KnowledgeDocumentListResponse(BaseModel):
    documents: List[KnowledgeDocumentInfo]
    total_chunks: int
    total_documents: int
    offset: int
    limit: int
    has_more: bool


class DeleteKnowledgeDocumentResponse(BaseModel):
    success: bool
    filename: str
    removed_chunks: int


# ── 历史消息 ────────────────────────────────────────────────────────────────

class MessageItem(BaseModel):
    id: int
    role: str                       # "user" | "assistant"
    content: str
    timestamp: Optional[str] = None
    intent: Optional[str] = None
    logic: Optional[str] = None
    domain: Optional[str] = None
    charts: Optional[List[Dict[str, Any]]] = None
    tables: Optional[List[Dict[str, Any]]] = None
    tools: Optional[List[Dict[str, Any]]] = None
    agentTrace: Optional[List[Dict[str, Any]]] = None
    response_blocks: Optional[List[Dict[str, Any]]] = None
    preprocessingIssues: Optional[Dict[str, Any]] = None
    dbQueryExport: Optional[Dict[str, Any]] = None
    metadata: Optional[Dict[str, Any]] = None


class MessagesResponse(BaseModel):
    session_id: str
    messages: List[MessageItem]


# ── 流式对话 SSE 数据结构 ───────────────────────────────────────────────────

class ChartItem(BaseModel):
    """charts 事件中单张图表的描述"""
    filename: str       # 文件名，如 chart_20260321_bar.html / chart_20260321_bar.png
    url: str            # 可直接访问的路径，如 /api/charts/chart_20260321_bar.html
    type: str           # 文件类型："html"（Plotly 交互图）或 "png"（matplotlib 静态图）
    chart_type: str     # 图表种类，如 "bar" / "scatter" / "population_pyramid"
    ref: Optional[str] = None


class TableItem(BaseModel):
    """tables 事件中单张表格的描述（xlsx 已转换为 HTML 静态文件）"""
    filename: str       # 文件名，如 table_20260321_0.html
    url: str            # 可直接访问的路径，如 /api/charts/table_20260321_0.html
    table_type: str     # 表格种类，如 "groupby" / "pivot" / "basic_stats"
    ref: Optional[str] = None


class ChatRequest(BaseModel):
    session_id: str
    query: str


class DBConnectionCreate(BaseModel):
    name: str
    db_type: Literal["mysql", "sqlite"]
    host: str
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None


class DBConnectionInfo(BaseModel):
    name: str
    db_type: str
    host: str
    port: Optional[int] = None
    database: Optional[str] = None
    username: Optional[str] = None


class DBTestResponse(BaseModel):
    success: bool
    latency_ms: Optional[int] = None
    error: Optional[str] = None


# ── 文件清除 ────────────────────────────────────────────────────────────────

class ClearFileResponse(BaseModel):
    success: bool


class ClearSessionMessagesResponse(BaseModel):
    success: bool


# ── 图表路径设置 ─────────────────────────────────────────────────────────────

class ChartsPathRequest(BaseModel):
    path: str


class ChartsPathResponse(BaseModel):
    success: bool
    path: str


# ── 系统状态 ────────────────────────────────────────────────────────────────

class StatusResponse(BaseModel):
    state: str
    intent: Optional[str]
    has_file: bool
    file_path: Optional[str]
    session_id: str
    session_title: Optional[str]
    message_count: int
    timestamp: str
