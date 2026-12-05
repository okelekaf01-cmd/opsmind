"""
FastAPI 数据模型定义
所有请求/响应的 Pydantic 模型
"""
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    version: str


# ── 用户与鉴权 ──────────────────────────────────────────────────────────────

class UserInfo(BaseModel):
    id: str
    email: str
    display_name: str
    is_active: bool
    is_admin: bool
    auth_provider: str = "local"
    created_at: str
    last_login_at: Optional[str] = None


class UserListResponse(BaseModel):
    users: List[UserInfo]


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class SendEmailCodeRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class SendEmailCodeResponse(BaseModel):
    success: bool


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    code: str = Field(min_length=6, max_length=6)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserInfo


class RegisterResponse(BaseModel):
    pending_verification: bool = True
    email: str


class VerifyEmailRequest(BaseModel):
    token: str


class LogoutResponse(BaseModel):
    success: bool


class SuccessResponse(BaseModel):
    success: bool


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8)


class UpdateProfileRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)


class AdminUserUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    is_active: Optional[bool] = None


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class WorkbenchSettings(BaseModel):
    theme: Literal["dark", "light"] = "dark"
    default_home: Literal["chat", "knowledge", "settings"] = "chat"
    default_report_format: Literal["md", "pdf"] = "md"
    context_auto_compress_enabled: bool = True
    context_auto_compress_threshold: int = Field(default=24, ge=8, le=200)
    context_summary_refresh_interval: int = Field(default=8, ge=1, le=100)
    recent_messages_with_summary: int = Field(default=8, ge=1, le=50)


class WorkbenchSettingsUpdate(BaseModel):
    theme: Optional[Literal["dark", "light"]] = None
    default_home: Optional[Literal["chat", "knowledge", "settings"]] = None
    default_report_format: Optional[Literal["md", "pdf"]] = None
    context_auto_compress_enabled: Optional[bool] = None
    context_auto_compress_threshold: Optional[int] = Field(default=None, ge=8, le=200)
    context_summary_refresh_interval: Optional[int] = Field(default=None, ge=1, le=100)
    recent_messages_with_summary: Optional[int] = Field(default=None, ge=1, le=50)


class AdminSettings(BaseModel):
    charts_path: str
    report_default_format: Literal["md", "pdf"] = "md"
    context_auto_compress_enabled: bool = True
    context_auto_compress_threshold: int = Field(default=24, ge=8, le=200)
    context_summary_refresh_interval: int = Field(default=8, ge=1, le=100)
    recent_messages_with_summary: int = Field(default=8, ge=1, le=50)


class AdminSettingsUpdate(BaseModel):
    charts_path: Optional[str] = None
    report_default_format: Optional[Literal["md", "pdf"]] = None
    context_auto_compress_enabled: Optional[bool] = None
    context_auto_compress_threshold: Optional[int] = Field(default=None, ge=8, le=200)
    context_summary_refresh_interval: Optional[int] = Field(default=None, ge=1, le=100)
    recent_messages_with_summary: Optional[int] = Field(default=None, ge=1, le=50)


# ── 会话管理 ────────────────────────────────────────────────────────────────

class SessionInfo(BaseModel):
    id: str
    name: str
    created_at: str
    has_file: bool
    project_id: Optional[str] = None


class SessionListResponse(BaseModel):
    sessions: List[SessionInfo]


class CreateSessionRequest(BaseModel):
    name: Optional[str] = "新对话"


class CreateSessionResponse(BaseModel):
    session_id: str
    name: str
    project_id: Optional[str] = None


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


# ── 数据库连接（数据仓库模式） ──────────────────────────────────────────────

class DBConnectionConfig(BaseModel):
    dialect: Literal["mysql", "sqlite", "postgresql", "duckdb"]
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    password: Optional[str] = None
    database: Optional[str] = None
    file: Optional[str] = None   # sqlite/duckdb
    params: Optional[Dict[str, str]] = None
    display_name: Optional[str] = Field(default=None, max_length=80)


class DBConnectionTestRequest(BaseModel):
    config: DBConnectionConfig


class DBConnectionTestResponse(BaseModel):
    success: bool
    dialect: Optional[str] = None
    elapsed_ms: Optional[int] = None
    tables: Optional[List[str]] = None
    error: Optional[str] = None


class DBConnectionSaveRequest(BaseModel):
    config: DBConnectionConfig


class DBConnectionInfo(BaseModel):
    connected: bool
    display_name: Optional[str] = None
    dialect: Optional[str] = None
    database: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    file: Optional[str] = None
    password_set: bool = False
    table_count: Optional[int] = None


class DBSchemaColumn(BaseModel):
    name: str
    type: str
    nullable: bool = True
    is_primary: bool = False
    comment: Optional[str] = ""


class DBSchemaTable(BaseModel):
    table: str
    columns: List[DBSchemaColumn] = Field(default_factory=list)
    primary_keys: List[str] = Field(default_factory=list)
    sample_rows: List[Dict[str, Any]] = Field(default_factory=list)


class DBSchemaResponse(BaseModel):
    dialect: Optional[str] = None
    database: Optional[str] = None
    table_count: int = 0
    table_names: List[str] = Field(default_factory=list)
    tables: List[DBSchemaTable] = Field(default_factory=list)


class SessionModeUpdateRequest(BaseModel):
    mode: Literal["file", "db"]


class SessionModeResponse(BaseModel):
    success: bool
    mode: Literal["file", "db"]


class KnowledgeUploadResponse(BaseModel):
    success: bool
    filename: str
    chunks_added: int
    replaced_chunks_removed: int
    total_chunks: int
    collection: Optional[str] = None
    document_id: Optional[str] = None
    status: Optional[str] = None


class KnowledgeDocumentInfo(BaseModel):
    id: str
    filename: str
    display_name: str
    collection_type: Literal["system", "enterprise"]
    category: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    status: str
    chunk_count: int = 0
    uploaded_by: Optional[str] = None
    size_bytes: Optional[int] = None
    created_at: str
    updated_at: str
    error_message: Optional[str] = None


class KnowledgeDocumentCreateResponse(BaseModel):
    success: bool
    document: KnowledgeDocumentInfo


class KnowledgeDocumentUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None


class KnowledgeChunkInfo(BaseModel):
    chunk_id: str
    chunk_index: int
    text: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class KnowledgeChunkListResponse(BaseModel):
    document_id: str
    filename: str
    chunks: List[KnowledgeChunkInfo]


class KnowledgeCategoriesResponse(BaseModel):
    categories: List[str]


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
    document_id: Optional[str] = None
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


from src.services.collaboration_contracts import CollaborationInput


class ChatRequest(BaseModel):
    session_id: str
    query: str
    deep_thinking: bool = False  # Deprecated: 使用 model_preset 替代
    model_preset: Optional[str] = None  # "fast" | "deep" | "pro"
    mode: Literal["auto", "ask", "investigate"] = "auto"
    collaboration: CollaborationInput | None = None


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


# ── DataSpace（任务方案 v3） ────────────────────────────────────────────────


class DataSpaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: Optional[str] = Field(default="", max_length=500)


class DataSpaceUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)


class DataSpaceTableSummary(BaseModel):
    table: str
    row_count: int
    column_count: int
    pk_candidates: List[str] = Field(default_factory=list)
    composite_pk_candidates: List[List[str]] = Field(default_factory=list)


class DataSpaceFKSummary(BaseModel):
    from_table: str
    from_col: str
    to_table: str
    to_col: str
    overlap_pct: Optional[float] = None


class DataSpaceIngestSummary(BaseModel):
    """import_report.json 的精简摘要，避免一次性返回全量字段。"""
    table_count: int = 0
    fk_candidate_count: int = 0
    skipped_file_count: int = 0
    total_row_count: int = 0
    tables: List[DataSpaceTableSummary] = Field(default_factory=list)
    fk_candidates: List[DataSpaceFKSummary] = Field(default_factory=list)


class DataSpaceInfo(BaseModel):
    id: str
    name: str
    description: str = ""
    db_path: str
    db_dialect: str = "duckdb"
    owner_user_id: Optional[str] = None
    created_at: str
    last_active_at: str
    ingest_report_path: Optional[str] = None
    # 任务表 join 出来的最近一次任务概况；列表页用
    last_task_id: Optional[str] = None
    last_task_status: Optional[str] = None
    last_task_finished_at: Optional[str] = None
    last_task_error: Optional[str] = None


class DataSpaceListResponse(BaseModel):
    dataspaces: List[DataSpaceInfo] = Field(default_factory=list)


class DataSpaceDetailResponse(DataSpaceInfo):
    ingest_summary: Optional[DataSpaceIngestSummary] = None


class DataSpaceTaskInfo(BaseModel):
    task_id: str
    space_id: str
    status: str   # pending|ingesting|building_kb|done|ingest_failed|build_kb_failed|cleanup_failed
    started_at: str
    finished_at: Optional[str] = None
    error: Optional[str] = None
    ingest_summary: Optional[DataSpaceIngestSummary] = None
    kb_summary: Optional[Dict[str, Any]] = None


class DataSpaceIngestResponse(BaseModel):
    """POST /dataspaces/{id}/ingest 立即返回的内容。"""
    task_id: str
    space_id: str
    status: str
    accepted_files: List[str] = Field(default_factory=list)


class DataSpaceBuildKBResponse(BaseModel):
    """POST /dataspaces/{id}/build_kb（可选重建入口）立即返回。"""
    task_id: str
    space_id: str
    status: str


class DataSpaceDeleteResponse(BaseModel):
    success: bool
    space_id: str
    db_file_dropped: bool = False


class SessionAttachDataspaceRequest(BaseModel):
    """传 None 表示解绑。"""
    dataspace_id: Optional[str] = None


class SessionAttachDataspaceResponse(BaseModel):
    success: bool
    session_id: str
    dataspace_id: Optional[str] = None
    db_connection: Optional[DBConnectionInfo] = None


# ── Data Project ────────────────────────────────────────────────────────────

class DataProjectCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)


class DataProjectUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)


class DataProjectInfo(BaseModel):
    project_id: str
    name: str
    description: str = ""
    source_kind: Optional[Literal["database", "dataspace"]] = None
    dataspace_id: Optional[str] = None
    table_count: Optional[int] = None
    session_count: int = 0
    created_at: str
    updated_at: str


class DataProjectListResponse(BaseModel):
    projects: List[DataProjectInfo] = Field(default_factory=list)


class DataProjectDatabaseConnectionRequest(BaseModel):
    config: DBConnectionConfig


class DataProjectBindDataspaceRequest(BaseModel):
    dataspace_id: str = Field(min_length=1)


class DataProjectSourceInfo(BaseModel):
    connected: bool
    source_kind: Optional[Literal["database", "dataspace"]] = None
    dataspace_id: Optional[str] = None
    display_name: Optional[str] = None
    dialect: Optional[str] = None
    database: Optional[str] = None
    host: Optional[str] = None
    port: Optional[int] = None
    user: Optional[str] = None
    password_set: bool = False
    table_count: Optional[int] = None


class SessionProjectUpdateRequest(BaseModel):
    project_id: Optional[str] = Field(default=None, min_length=1)


class SessionProjectResponse(BaseModel):
    session_id: str
    project: Optional[DataProjectInfo] = None
