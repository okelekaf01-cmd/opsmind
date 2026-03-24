// ─────────────────────────────────────────────────────────────
//  types/index.ts — 全局类型定义（PM 定稿，不得自行修改）
// ─────────────────────────────────────────────────────────────

export type MessageRole = 'user' | 'assistant' | 'info' | 'error'
export type IntentType  = 'CHAT' | 'RAG' | 'DATA' | 'MIXED'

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
}

export interface TableItem {
  filename: string   // e.g. "table_20260321_143022_0.html"
  url:      string   // "/api/charts/table_20260321_143022_0.html"
}

// ── 工具调用（ToolCallCard 使用）─────────────────────────────

export interface ToolCall {
  name:      string
  status:    'running' | 'done' | 'error'
  errorMsg?: string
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
  charts?:     ChartItem[]
  tables?:     TableItem[]
  tools?:      ToolCall[]                   // 降级方案合成的工具调用列表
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
