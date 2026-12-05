// ─────────────────────────────────────────────────────────────
//  types/index.ts — 全局类型定义（PM 定稿，不得自行修改）
// ─────────────────────────────────────────────────────────────

export type MessageRole = 'user' | 'assistant' | 'info' | 'error'
export type IntentType  = 'CHAT' | 'RAG' | 'DATA' | 'MIXED'

// ── 鉴权 ─────────────────────────────────────────────────────

export interface AuthUser {
  id: string
  email: string
  display_name: string
  is_active: boolean
  is_admin: boolean
  auth_provider: string
  created_at: string
  last_login_at?: string | null
}

export interface LoginResponse {
  access_token: string
  token_type: 'bearer'
  user: AuthUser
}

export interface RegisterResponse {
  pending_verification: boolean
  email: string
}

export interface WorkbenchSettings {
  theme: 'dark' | 'light'
  default_home: 'chat' | 'knowledge' | 'settings'
  default_report_format: 'md' | 'pdf'
  context_auto_compress_enabled: boolean
  context_auto_compress_threshold: number
  context_summary_refresh_interval: number
  recent_messages_with_summary: number
}

export interface AdminSettings {
  charts_path: string
  report_default_format: 'md' | 'pdf'
  context_auto_compress_enabled: boolean
  context_auto_compress_threshold: number
  context_summary_refresh_interval: number
  recent_messages_with_summary: number
}

// ── 会话 ──────────────────────────────────────────────────────

export interface Session {
  id:         string
  name:       string
  created_at: string
  has_file:   boolean
  project_id?: string | null
  project?:    DataProjectSummary | null
}

export interface DataProjectSummary {
  project_id: string
  name:       string
  source_kind?: 'database' | 'dataspace' | null
}

export interface DataProjectInfo extends DataProjectSummary {
  description:   string
  dataspace_id?: string | null
  connection?:    DBConnectionInfo | null
  table_count?:   number | null
  session_count?: number
  created_at:    string
  updated_at:    string
}

export interface DataProjectListResponse {
  projects: DataProjectInfo[]
}

// ── 上传文件信息 ───────────────────────────────────────────────

export interface FileInfo {
  name:      string
  rows:      number
  columns:   number
  sessionId: string
  preview?:  Record<string, unknown>[]
  structure?: StructureInfo | null
}

// ── 可视化产物 ────────────────────────────────────────────────
// 与后端 schemas.py ChartItem / TableItem 对齐：只有 filename + url

export interface ChartItem {
  filename:   string              // e.g. "chart_20260321_143022_bar.html"
  url:        string              // "/api/charts/chart_20260321_143022_bar.html"
  type?:      'html' | 'png'     // html → Plotly 交互图；png → 下载
  chart_type?: string            // e.g. "bar"
  ref?:       string
  download_url?: string
  download_filename?: string
}

export interface TableItem {
  filename: string   // e.g. "table_20260321_143022_0.html"
  url:      string   // "/api/charts/table_20260321_143022_0.html"
  table_type?: string
  ref?: string
  download_url?: string
  download_filename?: string
}

// ── 工具调用（ToolCallCard 使用）─────────────────────────────

export interface ToolCall {
  name:         string
  status:       'running' | 'done' | 'error'
  errorMsg?:    string
  args_summary?: string
  started_at?:  number
  duration_ms?: number
}

export interface AssistantParagraphBlock {
  type: 'paragraph'
  id?: string
  text?: string
  content?: string
}

export interface AssistantChartRefBlock {
  type: 'chart_ref'
  id?: string
  ref?: string | number
  index?: number
  filename?: string
  url?: string
  chart?: ChartItem
  chart_type?: string
}

export interface AssistantTableRefBlock {
  type: 'table_ref'
  id?: string
  ref?: string | number
  index?: number
  filename?: string
  url?: string
  table?: TableItem
  table_type?: string
}

export interface WorkspaceRefBlock {
  type: 'workspace_ref'; version: 1; project_id: string; session_id: string; turn_id: string
  kind: 'query' | 'chart' | 'dashboard'; id: string; revision: number; title: string; status: 'review' | 'saved'
  draft_id?: string | null; draft_revision?: number | null; result_id?: string; operation_id?: string
}

export type AssistantResponseBlock =
  | AssistantParagraphBlock
  | AssistantChartRefBlock
  | AssistantTableRefBlock
  | WorkspaceRefBlock

export interface AgentTraceEntry {
  message: string
  phase?: string
  level?: 'info' | 'warning' | 'error'
  timestamp?: string
}

export type PreprocessIssueType =
  | 'wide_table'
  | 'subtotal_rows'
  | 'unit_in_colname'
  | 'multi_header'
  | 'metadata_rows'
  | 'special_missing'
  | 'transposed'
  | 'duplicate_cols'

export type PreprocessAction = 'confirm' | 'revert' | 'apply'

export interface PreprocessIssue {
  issue_type?:         PreprocessIssueType
  user_message?:       string
  params?:             Record<string, unknown> | null
  confidence?:         number
  type?:               PreprocessIssueType
  summary?:            string
  suggestion_text?:    string
  fix_params?:         Record<string, unknown> | null
  columns_explanation?: string
  llm_confidence?:     number
}

export interface PreprocessingIssues {
  auto_applied: PreprocessIssue[]
  ask_issues:   PreprocessIssue[]
  inform_issues: PreprocessIssue[]
}

// ── 消息 ──────────────────────────────────────────────────────

export interface Message {
  id:          string                       // 前端生成 UUID
  session_id:  string
  role:        MessageRole
  content:     string                       // 主文本（流式拼接目标）
  timestamp:   string                       // "HH:MM"
  intent?:     IntentType
  logic?:      string                       // e.g. "TREND"
  domain?:     string                       // e.g. "FINANCE"
  blocks?:     AssistantResponseBlock[]
  response_blocks?: AssistantResponseBlock[]
  responseBlocks?: AssistantResponseBlock[]
  charts?:     ChartItem[]
  tables?:     TableItem[]
  tools?:      ToolCall[]                   // 降级方案合成的工具调用列表
  agentTrace?: AgentTraceEntry[]
  preprocessingIssues?: PreprocessingIssues
  isStreaming?: boolean                     // 流式进行中标记
  error?:      boolean                      // 断线/失败态
  metadata?:   Record<string, unknown>
  dbQueryExport?: DBQueryExport
  // Evidence Pack
  verified?:       boolean
  packId?:         string
  executionMode?:  string
  toolCallsLog?:   ToolCallLogEntry[]
}

export interface ToolCallLogEntry {
  tool_name:    string
  args_summary?: string
  status:       'success' | 'error' | 'skipped'
  duration_ms:  number
  error?:       string | null
}

// ── API 响应 ─────────────────────────────────────────────────

export interface SessionListResponse {
  sessions: Session[]
}

export interface CreateSessionResponse {
  session_id: string
  name:       string
  project_id?: string | null
}

export interface StructureInfo {
  needs_attention:  boolean
  format:           'wide_year' | 'wide_date' | 'normal'
  year_cols:        string[]
  text_cols:        string[]
  nan_cols:         string[]
  unnamed_cols:     string[]
  inferred_names:   Record<string, string>
  suggested_config: TableMeltConfig | null
}

export interface TableMeltConfig {
  action:       'melt'
  id_vars:      string[]
  value_vars:   string[]
  var_name:     string
  value_name:   string
  rename_id_var?: string
  drop_cols:    string[]
}

export interface UploadResponse {
  success:   boolean
  filename:  string
  rows:      number
  columns:   number
  preview:   Record<string, unknown>[]
  structure: StructureInfo | null
}

export interface HistoryResponse {
  messages: Message[]
}

export type KnowledgeCollectionType = 'system' | 'enterprise'
export type KnowledgeDocumentStatus = 'processing' | 'ready' | 'failed'

export interface KnowledgeDocumentInfo {
  id: string
  filename: string
  display_name: string
  collection_type: KnowledgeCollectionType
  category?: string | null
  tags: string[]
  status: KnowledgeDocumentStatus
  chunk_count: number
  uploaded_by?: string | null
  size_bytes?: number | null
  created_at: string
  updated_at: string
  error_message?: string | null
}

export interface KnowledgeDocumentListResponse {
  documents: KnowledgeDocumentInfo[]
  total_chunks: number
  total_documents: number
  offset: number
  limit: number
  has_more: boolean
}

export interface KnowledgeChunkInfo {
  chunk_id: string
  chunk_index: number
  text: string
  metadata: Record<string, unknown>
}

export interface SystemStatus {
  state:          string          // "success" | "error" | "idle"
  intent:         string | null
  has_file:       boolean
  file_path:      string | null
  session_id:     string
  session_title:  string | null
  message_count:  number
  timestamp:      string
}

// ── 数据仓库（DB）模式 ──────────────────────────────────────────

export type DBDialect = 'mysql' | 'sqlite' | 'postgresql' | 'duckdb'
export type SessionMode = 'file' | 'db'

export interface DBConnectionConfig {
  dialect:       DBDialect
  host?:         string
  port?:         number
  user?:         string
  password?:     string
  database?:     string
  file?:         string
  params?:       Record<string, string>
  display_name?: string
}

export interface DBConnectionInfo {
  connected:     boolean
  display_name?: string | null
  dialect?:      DBDialect | null
  database?:     string | null
  host?:         string | null
  port?:         number | null
  user?:         string | null
  file?:         string | null
  password_set?: boolean
  table_count?:  number | null
}

export interface DBConnectionTestResponse {
  success:      boolean
  dialect?:     DBDialect | null
  elapsed_ms?:  number | null
  tables?:      string[] | null
  error?:       string | null
}

export interface DBSchemaColumn {
  name:        string
  type:        string
  nullable:    boolean
  is_primary:  boolean
  comment?:    string
}

export interface DBSchemaTable {
  table:        string
  columns:      DBSchemaColumn[]
  primary_keys: string[]
  sample_rows:  Record<string, unknown>[]
}

export interface DBSchemaResponse {
  dialect?:     string | null
  database?:    string | null
  table_count:  number
  table_names:  string[]
  tables:       DBSchemaTable[]
}

export interface RepairStep {
  stage:        string  // classify | rule_repair | llm_repair | retry_execute
  success:      boolean
  reason?:      string
  before_sql?:  string | null
  after_sql?:   string | null
  elapsed_ms?:  number
  extra?:       Record<string, unknown>
}

export interface SanityIssue {
  kind:               string  // result_empty | join_inflation_suspected | missing_filter_hint | ...
  severity:           'info' | 'warn' | 'error' | string
  description:        string
  suggested_action?:  string
  metric?:            Record<string, unknown>
}

export interface SQLLineage {
  sql?:                 string
  referenced_tables?:   string[]
  join_path?:           Record<string, unknown> | null
  execution_mode?:      string
}

export interface DBQueryExport {
  mode?:        string
  filename?:    string
  file_path?:   string
  total_rows?:  number
  columns?:     string[]
  preview_rows?: Record<string, unknown>[]
  truncated?:   boolean
  elapsed_ms?:  number
  sql?:         string
  risk_level?:  string
  warnings?:    string[]
  message?:     string
  // 周期 3/4 新增字段
  auto_repaired?:        boolean
  auto_repair_category?: string | null
  repair_history?:       RepairStep[]
  sanity_issues?:        SanityIssue[]
  sql_lineage?:          SQLLineage | null
}


// ── DataSpace（任务方案 v3 T4.1） ───────────────────────────────────

export type DataSpaceTaskStatus =
  | 'pending'
  | 'ingesting'
  | 'building_kb'
  | 'done'
  | 'ingest_failed'
  | 'build_kb_failed'
  | 'cleanup_failed'

export interface DataSpaceTableSummary {
  table:                    string
  row_count:                number
  column_count:             number
  pk_candidates:            string[]
  composite_pk_candidates:  string[][]
}

export interface DataSpaceFKSummary {
  from_table:   string
  from_col:     string
  to_table:     string
  to_col:       string
  overlap_pct?: number | null
}

export interface DataSpaceIngestSummary {
  table_count:        number
  fk_candidate_count: number
  skipped_file_count: number
  total_row_count:    number
  tables:             DataSpaceTableSummary[]
  fk_candidates:      DataSpaceFKSummary[]
}

export interface DataSpaceInfo {
  id:                       string
  name:                     string
  description:              string
  db_path:                  string
  db_dialect:               string
  owner_user_id?:           string | null
  created_at:               string
  last_active_at:           string
  ingest_report_path?:      string | null
  last_task_id?:            string | null
  last_task_status?:        DataSpaceTaskStatus | string | null
  last_task_finished_at?:   string | null
  last_task_error?:         string | null
}

export interface DataSpaceListResponse {
  dataspaces: DataSpaceInfo[]
}

export interface DataSpaceDetailResponse extends DataSpaceInfo {
  ingest_summary?: DataSpaceIngestSummary | null
}

export interface DataSpaceTaskInfo {
  task_id:          string
  space_id:         string
  status:           DataSpaceTaskStatus | string
  started_at:       string
  finished_at?:     string | null
  error?:           string | null
  ingest_summary?:  DataSpaceIngestSummary | null
  kb_summary?:      Record<string, unknown> | null
}

export interface DataSpaceIngestResponse {
  task_id:         string
  space_id:        string
  status:          DataSpaceTaskStatus | string
  accepted_files:  string[]
}

export interface DataSpaceBuildKBResponse {
  task_id:  string
  space_id: string
  status:   DataSpaceTaskStatus | string
}

export interface DataSpaceDeleteResponse {
  success:          boolean
  space_id:         string
  db_file_dropped:  boolean
}

// ── 知识图谱可视化 ──────────────────────────────────────────────────────

export interface GraphNode {
  id:          string
  name:        string
  category:    number
  symbolSize:  number
}

export interface GraphEdge {
  source:     string
  target:     string
  label:      string
  value:      number
  lineStyle:  { color: string; type: string; width: number }
}

export interface DataSpaceGraphResponse {
  nodes:       GraphNode[]
  edges:       GraphEdge[]
  categories:  { name: string }[]
}

export interface SessionAttachDataspaceResponse {
  success:        boolean
  session_id:     string
  dataspace_id?:  string | null
  db_connection?: DBConnectionInfo | null
}
