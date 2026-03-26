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

export interface WorkbenchSettings {
  theme: 'dark' | 'light'
  default_home: 'chat' | 'data-sources' | 'knowledge' | 'settings'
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
}

export interface TableItem {
  filename: string   // e.g. "table_20260321_143022_0.html"
  url:      string   // "/api/charts/table_20260321_143022_0.html"
  table_type?: string
  ref?: string
}

// ── 工具调用（ToolCallCard 使用）─────────────────────────────

export interface ToolCall {
  name:      string
  status:    'running' | 'done' | 'error'
  errorMsg?: string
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

export type AssistantResponseBlock =
  | AssistantParagraphBlock
  | AssistantChartRefBlock
  | AssistantTableRefBlock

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

export interface DBConnectionInfo {
  name: string
  db_type: 'mysql' | 'sqlite'
  host: string
  port?: number | null
  database?: string | null
  username?: string | null
}

export interface DBConnectionDraft extends DBConnectionInfo {
  password?: string | null
}

export interface DBTestResponse {
  success: boolean
  latency_ms?: number | null
  error?: string | null
}

export interface DBQueryExport {
  mode: 'inline' | 'exported'
  filename: string
  total_rows: number
  columns: string[]
  preview_rows: Record<string, unknown>[]
  message: string
  file_path?: string
}

export interface ReportTableData {
  columns: string[]
  rows: Record<string, unknown>[]
}

export interface ReportSection {
  heading: string
  content: string
  charts: string[]
  tables: ReportTableData[]
}

export interface ReportPreview {
  title: string
  generated_at: string
  session_id: string
  user_display_name: string
  summary: string
  sections: ReportSection[]
  data_sources: string[]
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
  dbQueryExport?: DBQueryExport
  isStreaming?: boolean                     // 流式进行中标记
  error?:      boolean                      // 断线/失败态
  metadata?:   Record<string, unknown>
}

// ── API 响应 ─────────────────────────────────────────────────

export interface SessionListResponse {
  sessions: Session[]
}

export interface CreateSessionResponse {
  session_id: string
  name:       string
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
