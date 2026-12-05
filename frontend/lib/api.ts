/**
 * lib/api.ts — 封装所有 fetch 调用（非流式）
 * 流式 SSE 由 lib/useSSE.ts 单独处理
 */

import { clearToken, getToken } from '@/lib/auth'
import type {
  AdminSettings,
  AuthUser,
  DataSpaceBuildKBResponse,
  DataSpaceDeleteResponse,
  DataSpaceDetailResponse,
  DataSpaceGraphResponse,
  DataSpaceIngestResponse,
  DataSpaceInfo,
  DataSpaceListResponse,
  DataSpaceTaskInfo,
  DataProjectInfo,
  DataProjectListResponse,
  DBConnectionConfig,
  DBConnectionInfo,
  DBConnectionTestResponse,
  DBSchemaResponse,
  HistoryResponse,
  KnowledgeChunkInfo,
  KnowledgeDocumentInfo,
  KnowledgeDocumentListResponse,
  LoginResponse,
  RegisterResponse,
  Session,
  SessionAttachDataspaceResponse,
  SessionListResponse,
  SessionMode,
  CreateSessionResponse,
  SystemStatus,
  TableMeltConfig,
  PreprocessAction,
  PreprocessIssueType,
  UploadResponse,
  WorkbenchSettings,
} from '@/types'

export interface KnowledgeUploadResponse {
  success: boolean
  filename: string
  chunks_added: number
  replaced_chunks_removed: number
  total_chunks: number
  collection?: string | null
  document_id?: string | null
  status?: string | null
}

export interface DeleteKnowledgeDocumentResponse {
  success: boolean
  filename: string
  document_id?: string | null
  removed_chunks: number
}

export interface AdminManagedUser {
  id: string
  email: string
  display_name: string
  is_active: boolean
  is_admin: boolean
  auth_provider: string
  created_at: string
  last_login_at?: string | null
}

interface RequestOptions extends RequestInit {
  skipAuth?: boolean
  responseType?: 'json' | 'blob' | 'text'
}

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, '') || ''

export function resolveApiUrl(path: string): string {
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
}

function redirectToLogin(): void {
  if (typeof window === 'undefined') return
  if (window.location.pathname === '/login') return
  window.location.href = '/login'
}

export async function request<T>(
  path: string,
  init?: RequestOptions,
): Promise<T> {
  const headers = new Headers(init?.headers ?? {})
  const body = init?.body
  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData

  if (!isFormData && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  if (!init?.skipAuth) {
    const token = getToken()
    if (token) {
      headers.set('Authorization', `Bearer ${token}`)
    }
  }

  const res = await fetch(resolveApiUrl(path), {
    ...init,
    headers,
  })

  if (res.status === 401 && !init?.skipAuth) {
    clearToken()
    redirectToLogin()
    throw new Error('[401] 未登录或登录已过期')
  }

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(`[${res.status}] ${text}`)
  }

  if (init?.responseType === 'blob') {
    return res.blob() as Promise<T>
  }
  if (init?.responseType === 'text') {
    return res.text() as Promise<T>
  }
  if (res.status === 204) {
    return undefined as T
  }
  return res.json() as Promise<T>
}

// Project analytics uses the same authenticated transport as the other adapters.
export interface RevenueDefinition {
  name: string
  orders_table: string
  order_id: string
  order_date: string
  order_amount: string
  order_status: string
  paid_status: string
  refunds_table: string
  refund_id: string
  refund_order_id: string
  refund_date: string
  refund_amount: string
  refund_status: string | null
  completed_refund_status: string | null
  dimension: string | null
  refund_attribution: 'refund_date' | 'order_date'
  currency: 'CNY' | 'USD' | 'EUR' | 'GBP' | 'JPY'
  timezone: 'Asia/Shanghai' | 'UTC'
}
export interface ComparisonWindow {
  current_start: string
  current_end: string
  baseline_start: string
  baseline_end: string
  data_complete_through: string
}
export interface RevenueSnapshot {
  definition: RevenueDefinition
  definition_revision: number
  queried_at: string
  periods: Record<'current' | 'baseline', { start: string; end: string; gross: number | null; refunds: number | null; net: number | null; data_state: string; groups: { segment: string; gross: number; refunds: number; net: number }[] }>
  changes: { gross: number | null; refunds: number | null; net: number | null; net_rate: number | null }
  contributions: { segment: string; change: number }[]
  hypotheses?: { hypothesis: string; method: string; status: 'supported' | 'refuted' | 'inconclusive'; value: number | null }[]
  parent_refresh_id?: string
  summary?: string
  parameters: ComparisonWindow
  checks: { semantic: string; quality: Record<string, number>; calculation: string; freshness: string }
  evidence: { tool: string; sql: string | null; data: unknown }[]
  evidence_id: string
  limitations: string[]
}
export interface AnalyticsDashboard {
  id: string
  revision: number
  definition: RevenueDefinition
  confirmed_at: string | null
  latest_successful: string | null
}
export interface AnalyticsRun {
  id: string
  dashboard_id: string
  revision: number
  operation: 'refresh' | 'investigate' | 'rerun'
  status: 'pending' | 'running' | 'finalizing' | 'succeeded' | 'failed' | 'cancelled' | 'timed_out' | 'interrupted'
  parameters: ComparisonWindow
  result: RevenueSnapshot | null
  error: string | null
  created_at: string
  session_id: string | null
}
export interface AnalysisPlaybook {
  id: string
  dashboard_id: string
  revision: number
  name: string
  parent_id: string
}
export interface AnalyticsState {
  dashboards: AnalyticsDashboard[]
  runs: AnalyticsRun[]
  playbooks: AnalysisPlaybook[]
}
function analyticsPath(projectId: string, suffix = '') {
  return `/api/data-projects/${encodeURIComponent(projectId)}/analytics${suffix}`
}
export function getAnalytics(projectId: string): Promise<AnalyticsState> {
  return request(analyticsPath(projectId))
}
export function saveAnalyticsDashboard(projectId: string, definition: RevenueDefinition, dashboard?: AnalyticsDashboard): Promise<AnalyticsDashboard> {
  return request(analyticsPath(projectId, dashboard ? `/dashboards/${encodeURIComponent(dashboard.id)}` : '/dashboards'), {
    method: dashboard ? 'PUT' : 'POST', body: JSON.stringify({ definition, expected_revision: dashboard?.revision ?? null }),
  })
}
export function confirmAnalyticsDashboard(projectId: string, dashboard: AnalyticsDashboard): Promise<AnalyticsDashboard> {
  return request(analyticsPath(projectId, `/dashboards/${encodeURIComponent(dashboard.id)}/confirm`), { method: 'POST', body: JSON.stringify({ revision: dashboard.revision }) })
}
export function startAnalyticsRefresh(projectId: string, dashboardId: string, window: ComparisonWindow): Promise<AnalyticsRun> {
  return request(analyticsPath(projectId, `/dashboards/${encodeURIComponent(dashboardId)}/refresh`), { method: 'POST', body: JSON.stringify(window) })
}
export function startAnalyticsInvestigation(projectId: string, dashboardId: string, refreshId: string): Promise<AnalyticsRun> {
  return request(analyticsPath(projectId, `/dashboards/${encodeURIComponent(dashboardId)}/investigate`), { method: 'POST', body: JSON.stringify({ refresh_id: refreshId }) })
}
export function getAnalyticsRun(projectId: string, runId: string): Promise<AnalyticsRun> {
  return request(analyticsPath(projectId, `/runs/${encodeURIComponent(runId)}`))
}
export function cancelAnalyticsRun(projectId: string, runId: string): Promise<{ accepted: boolean }> {
  return request(analyticsPath(projectId, `/runs/${encodeURIComponent(runId)}/cancel`), { method: 'POST' })
}
export function saveAnalysisPlaybook(projectId: string, runId: string, name: string): Promise<AnalysisPlaybook> {
  return request(analyticsPath(projectId, '/playbooks'), { method: 'POST', body: JSON.stringify({ run_id: runId, name }) })
}
export function rerunAnalysisPlaybook(projectId: string, playbookId: string, window: ComparisonWindow): Promise<AnalyticsRun> {
  return request(analyticsPath(projectId, `/playbooks/${encodeURIComponent(playbookId)}/rerun`), { method: 'POST', body: JSON.stringify(window) })
}

// ── 鉴权 ──────────────────────────────────────────────────────

export async function login(email: string, password: string): Promise<LoginResponse> {
  return request('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
    skipAuth: true,
  })
}

export async function sendEmailCode(email: string): Promise<void> {
  await request('/api/auth/send-email-code', {
    method: 'POST',
    body: JSON.stringify({ email }),
    skipAuth: true,
  })
}

export async function register(
  email: string,
  password: string,
  code: string,
  displayName?: string,
): Promise<LoginResponse> {
  return request('/api/auth/register', {
    method: 'POST',
    body: JSON.stringify({
      email,
      password,
      code,
      display_name: displayName,
    }),
    skipAuth: true,
  })
}

export async function verifyEmail(token: string): Promise<LoginResponse> {
  return request('/api/auth/verify-email', {
    method: 'POST',
    body: JSON.stringify({ token }),
    skipAuth: true,
  })
}

export async function logout(): Promise<void> {
  await request('/api/auth/logout', {
    method: 'POST',
  })
}

export async function getFeishuAuthorizeUrl(next?: string): Promise<{ authorize_url: string }> {
  const params = next ? `?next=${encodeURIComponent(next)}` : ''
  return request(`/api/auth/feishu/authorize${params}`, { skipAuth: true })
}

export async function getCurrentUser(): Promise<AuthUser> {
  return request('/api/auth/me')
}

export async function updateProfile(displayName: string): Promise<AuthUser> {
  return request('/api/auth/me', {
    method: 'PATCH',
    body: JSON.stringify({ display_name: displayName }),
  })
}

export async function changePassword(oldPassword: string, newPassword: string): Promise<void> {
  await request('/api/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({
      old_password: oldPassword,
      new_password: newPassword,
    }),
  })
}

export async function getAdminUsers(): Promise<AdminManagedUser[]> {
  const data = await request<{ users: AdminManagedUser[] }>('/api/auth/admin/users')
  return data.users
}

export async function updateAdminUser(
  userId: string,
  payload: {
    display_name?: string
    is_active?: boolean
  },
): Promise<AdminManagedUser> {
  return request(`/api/auth/admin/users/${encodeURIComponent(userId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function adminResetUserPassword(userId: string, newPassword: string): Promise<void> {
  await request(`/api/auth/admin/users/${encodeURIComponent(userId)}/reset-password`, {
    method: 'POST',
    body: JSON.stringify({
      new_password: newPassword,
    }),
  })
}

// ── 会话 ──────────────────────────────────────────────────────

export async function getSessions(): Promise<Session[]> {
  const data = await request<SessionListResponse>('/api/sessions')
  return data.sessions
}

export async function createSession(name = '新对话'): Promise<CreateSessionResponse> {
  return request('/api/sessions', {
    method: 'POST',
    body: JSON.stringify({ name }),
  })
}

// ── 数据项目 ──────────────────────────────────────────────────

export async function listDataProjects(): Promise<DataProjectInfo[]> {
  const data = await request<DataProjectListResponse>('/api/data-projects')
  return data.projects
}

export async function getDataProject(projectId: string): Promise<DataProjectInfo> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}`)
}

export async function createDataProject(payload: {
  name: string
  description?: string
  dataspace_id?: string
}): Promise<DataProjectInfo> {
  return request('/api/data-projects', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateDataProject(
  projectId: string,
  payload: { name?: string; description?: string },
): Promise<DataProjectInfo> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function deleteDataProject(projectId: string): Promise<void> {
  await request(`/api/data-projects/${encodeURIComponent(projectId)}`, { method: 'DELETE' })
}

export async function saveDataProjectConnection(
  projectId: string,
  config: DBConnectionConfig,
): Promise<DBConnectionInfo> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}/database-connection`, {
    method: 'PUT',
    body: JSON.stringify({ config }),
  })
}

export async function bindDataProjectDataSpace(
  projectId: string,
  dataspaceId: string,
): Promise<DBConnectionInfo> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}/bind-dataspace`, {
    method: 'POST',
    body: JSON.stringify({ dataspace_id: dataspaceId }),
  })
}

export async function getDataProjectConnection(projectId: string): Promise<DBConnectionInfo> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}/connection`)
}

export async function getDataProjectSchema(projectId: string): Promise<DBSchemaResponse> {
  return request(`/api/data-projects/${encodeURIComponent(projectId)}/db-schema`)
}

export async function createDataProjectSession(
  projectId: string,
  name = '新调查',
): Promise<CreateSessionResponse> {
  const session = await request<{ id: string; name: string; project_id?: string | null }>(`/api/data-projects/${encodeURIComponent(projectId)}/sessions`, {
    method: 'POST',
    // 当前项目 API 由服务端生成默认名称；保留 name 参数，方便后续契约扩展。
    body: JSON.stringify({ name }),
  })
  return { session_id: session.id, name: session.name, project_id: session.project_id ?? projectId }
}

export async function listDataProjectSessions(projectId: string): Promise<Session[]> {
  const data = await request<SessionListResponse>(`/api/data-projects/${encodeURIComponent(projectId)}/sessions`)
  return data.sessions
}

export async function getSessionDataProject(sessionId: string): Promise<DataProjectInfo | null> {
  const data = await request<{ project: DataProjectInfo | null }>(`/api/sessions/${encodeURIComponent(sessionId)}/project`)
  return data.project
}

export async function deleteSession(sessionId: string): Promise<void> {
  await request(`/api/sessions/${sessionId}`, { method: 'DELETE' })
}

export async function renameSession(
  sessionId: string,
  name: string,
): Promise<void> {
  await request(`/api/sessions/${sessionId}`, {
    method: 'PATCH',
    body: JSON.stringify({ name }),
  })
}

// ── 消息历史 ──────────────────────────────────────────────────

export async function getMessages(sessionId: string): Promise<HistoryResponse> {
  return request(`/api/sessions/${sessionId}/messages`)
}

export async function clearSessionMessages(sessionId: string): Promise<void> {
  await request(`/api/sessions/${sessionId}/messages`, { method: 'DELETE' })
}

// ── 文件管理 ──────────────────────────────────────────────────

export async function getFileInfo(sessionId: string): Promise<UploadResponse> {
  return request(`/api/files/${sessionId}/info`)
}

export async function clearFile(sessionId: string): Promise<void> {
  await request(`/api/sessions/${sessionId}/file`, { method: 'DELETE' })
}

export async function setTableConfig(
  sessionId: string,
  config: TableMeltConfig | null,
): Promise<void> {
  await request(`/api/sessions/${sessionId}/table-config`, {
    method: 'PATCH',
    body: JSON.stringify({ config }),
  })
}

export async function updatePreprocessIssue(
  sessionId: string,
  issueType: PreprocessIssueType,
  action: PreprocessAction,
): Promise<void> {
  await request(`/api/sessions/${sessionId}/preprocess`, {
    method: 'PATCH',
    body: JSON.stringify({
      issue_type: issueType,
      action,
    }),
  })
}

// ── 系统设置 ──────────────────────────────────────────────────

export async function updateChartsPath(path: string): Promise<{ success: boolean; path: string }> {
  return request('/api/settings/charts-path', {
    method: 'PATCH',
    body: JSON.stringify({ path }),
  })
}

export async function getWorkbenchSettings(): Promise<WorkbenchSettings> {
  return request('/api/settings/workbench')
}

export async function updateWorkbenchSettings(
  payload: Partial<WorkbenchSettings>,
): Promise<WorkbenchSettings> {
  return request('/api/settings/workbench', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function getAdminSettings(): Promise<AdminSettings> {
  return request('/api/settings/admin')
}

export async function updateAdminSettings(
  payload: Partial<AdminSettings>,
): Promise<AdminSettings> {
  return request('/api/settings/admin', {
    method: 'PATCH',
    body: JSON.stringify(payload),
  })
}

export async function getStatus(sessionId?: string | null): Promise<SystemStatus> {
  const query = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return request(`/api/status${query}`)
}

// 通知后端取消正在跑的 ReAct 循环（立即释放 session 锁，agent 在下一轮检查时退出）。
// 不阻塞：fire-and-forget 风格，2 秒超时即视为成功（后端立即返回设置 cancel flag）。
export async function stopChat(sessionId: string): Promise<void> {
  if (!sessionId) return
  try {
    const ctrl = new AbortController()
    const timer = setTimeout(() => ctrl.abort(), 2000)
    await fetch(resolveApiUrl('/api/chat/stop'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
      body: JSON.stringify({ session_id: sessionId }),
      signal: ctrl.signal,
      credentials: 'include',
    }).finally(() => clearTimeout(timer))
  } catch {
    // 静默：即使 stop 端点失败，前端 abort SSE 后用户也能继续操作
    // 后端会在 cancel_event 超时（5 分钟 _SESSION_TIMEOUT）后自动释放锁
  }
}

// ── 文件上传 ──────────────────────────────────────────────────

const CHUNK_SIZE = 10 * 1024 * 1024  // 10 MB per chunk
export const LARGE_FILE_THRESHOLD = 50 * 1024 * 1024  // 50 MB → use chunked upload

export async function uploadFile(
  file: File,
  sessionId: string,
): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('session_id', sessionId)

  return request('/api/files/upload', {
    method: 'POST',
    body: form,
  })
}

export async function uploadDataSpaceFilesChunked(
  spaceId: string,
  files: File[],
  onProgress: (percent: number) => void,
  tableNameOverrides?: Record<string, string>,
): Promise<DataSpaceIngestResponse> {
  const token = getToken()
  const authHeaders: Record<string, string> = {}
  if (token) authHeaders['Authorization'] = `Bearer ${token}`

  const totalChunks = files.reduce((sum, f) => sum + Math.ceil(f.size / CHUNK_SIZE), 0)
  let chunksUploaded = 0
  const uploadMetas: Array<{ upload_id: string; filename: string }> = []

  for (const file of files) {
    const uploadId = crypto.randomUUID().replace(/-/g, '')
    const fileChunks = Math.ceil(file.size / CHUNK_SIZE)

    for (let i = 0; i < fileChunks; i++) {
      const start = i * CHUNK_SIZE
      const end = Math.min(start + CHUNK_SIZE, file.size)
      const form = new FormData()
      form.append('upload_id', uploadId)
      form.append('chunk_index', String(i))
      form.append('total_chunks', String(fileChunks))
      form.append('filename', file.name)
      form.append('chunk', file.slice(start, end), file.name)

      const res = await fetch(
        resolveApiUrl(`/api/dataspaces/${encodeURIComponent(spaceId)}/upload/chunk`),
        { method: 'POST', body: form, headers: authHeaders, credentials: 'include' },
      )
      if (!res.ok) {
        const text = await res.text().catch(() => '')
        throw new Error(text || `分块上传失败 (HTTP ${res.status})`)
      }

      chunksUploaded++
      onProgress(Math.round((chunksUploaded / totalChunks) * 100))
    }

    uploadMetas.push({ upload_id: uploadId, filename: file.name })
  }

  const finalForm = new FormData()
  finalForm.append('upload_ids_json', JSON.stringify(uploadMetas))
  if (tableNameOverrides && Object.keys(tableNameOverrides).length > 0) {
    finalForm.append('table_name_overrides_json', JSON.stringify(tableNameOverrides))
  }

  const finalRes = await fetch(
    resolveApiUrl(`/api/dataspaces/${encodeURIComponent(spaceId)}/upload/finalize`),
    { method: 'POST', body: finalForm, headers: authHeaders, credentials: 'include' },
  )
  if (!finalRes.ok) {
    const text = await finalRes.text().catch(() => '')
    throw new Error(text || `分块合并失败 (HTTP ${finalRes.status})`)
  }
  return finalRes.json() as Promise<DataSpaceIngestResponse>
}

// ── 知识库 ────────────────────────────────────────────────────

export async function uploadKnowledgeDocument(
  file: File,
  payload?: {
    display_name?: string
    category?: string
    tags?: string[]
    collection_type?: 'system' | 'enterprise'
  },
): Promise<KnowledgeUploadResponse> {
  const form = new FormData()
  form.append('file', file)
  if (payload?.display_name) form.append('display_name', payload.display_name)
  if (payload?.category) form.append('category', payload.category)
  if (payload?.collection_type) form.append('collection_type', payload.collection_type)
  for (const tag of payload?.tags ?? []) {
    form.append('tags', tag)
  }

  return request('/api/kb/documents', {
    method: 'POST',
    body: form,
  })
}

export async function getKnowledgeDocuments(options?: {
  q?: string
  offset?: number
  limit?: number
  category?: string
  status?: string
  tag?: string
  collectionType?: 'system' | 'enterprise'
}): Promise<KnowledgeDocumentListResponse> {
  const params = new URLSearchParams()
  if (options?.q) params.set('q', options.q)
  if (typeof options?.offset === 'number') params.set('offset', String(options.offset))
  if (typeof options?.limit === 'number') params.set('limit', String(options.limit))
  if (options?.category) params.set('category', options.category)
  if (options?.status) params.set('status', options.status)
  if (options?.tag) params.set('tag', options.tag)
  if (options?.collectionType) params.set('collection_type', options.collectionType)
  const query = params.toString()
  return request(`/api/kb/documents${query ? `?${query}` : ''}`)
}

export async function updateKnowledgeDocument(
  documentId: string,
  payload: {
    display_name?: string
    category?: string | null
    tags?: string[]
  },
): Promise<KnowledgeDocumentInfo> {
  const result = await request<{ document: KnowledgeDocumentInfo }>(
    `/api/kb/documents/${encodeURIComponent(documentId)}`,
    {
      method: 'PATCH',
      body: JSON.stringify(payload),
    },
  )
  return result.document
}

export async function deleteKnowledgeDocument(documentId: string): Promise<DeleteKnowledgeDocumentResponse> {
  return request(`/api/kb/documents/${encodeURIComponent(documentId)}`, {
    method: 'DELETE',
  })
}

export async function getKnowledgeDocumentChunks(documentId: string): Promise<KnowledgeChunkInfo[]> {
  const result = await request<{ chunks: KnowledgeChunkInfo[] }>(
    `/api/kb/documents/${encodeURIComponent(documentId)}/chunks`,
  )
  return result.chunks
}

export async function getKnowledgeCategories(): Promise<string[]> {
  const result = await request<{ categories: string[] }>('/api/kb/categories')
  return result.categories
}

// ── 数据库连接（DB 模式） ─────────────────────────────────────

export async function testDBConnection(
  config: DBConnectionConfig,
): Promise<DBConnectionTestResponse> {
  return request('/api/db/test', {
    method: 'POST',
    body: JSON.stringify({ config }),
  })
}

export async function saveDBConnection(
  sessionId: string,
  config: DBConnectionConfig,
): Promise<DBConnectionInfo> {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/db-connection`, {
    method: 'POST',
    body: JSON.stringify({ config }),
  })
}

export async function getDBConnection(
  sessionId: string,
): Promise<DBConnectionInfo> {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/db-connection`)
}

export async function disconnectDB(
  sessionId: string,
): Promise<{ success: boolean; mode: SessionMode }> {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/db-connection`, {
    method: 'DELETE',
  })
}

export async function getDBSchema(sessionId: string): Promise<DBSchemaResponse> {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/db-schema`)
}

export async function setSessionMode(
  sessionId: string,
  mode: SessionMode,
): Promise<{ success: boolean; mode: SessionMode }> {
  return request(`/api/sessions/${encodeURIComponent(sessionId)}/mode`, {
    method: 'PATCH',
    body: JSON.stringify({ mode }),
  })
}


// ── DataSpace（任务方案 v3 T4.2） ─────────────────────────────────


export async function listDataSpaces(): Promise<DataSpaceListResponse> {
  return request('/api/dataspaces')
}


export async function createDataSpace(
  name: string,
  description?: string,
): Promise<DataSpaceInfo> {
  return request('/api/dataspaces', {
    method: 'POST',
    body: JSON.stringify({ name, description: description ?? '' }),
  })
}


export async function getDataSpace(
  spaceId: string,
): Promise<DataSpaceDetailResponse> {
  return request(`/api/dataspaces/${encodeURIComponent(spaceId)}`)
}


export async function updateDataSpace(
  spaceId: string,
  patch: { name?: string; description?: string },
): Promise<DataSpaceInfo> {
  return request(`/api/dataspaces/${encodeURIComponent(spaceId)}`, {
    method: 'PATCH',
    body: JSON.stringify(patch),
  })
}


export async function deleteDataSpace(
  spaceId: string,
  options?: { dropDb?: boolean },
): Promise<DataSpaceDeleteResponse> {
  const dropDb = options?.dropDb ? 'true' : 'false'
  return request(`/api/dataspaces/${encodeURIComponent(spaceId)}?drop_db=${dropDb}`, {
    method: 'DELETE',
  })
}


export async function ingestDataSpace(
  spaceId: string,
  payload: {
    files?: File[]
    archive?: File
    tableNameOverrides?: Record<string, string>
  },
  onProgress?: (percent: number) => void,
): Promise<DataSpaceIngestResponse> {
  const form = new FormData()
  if (payload.archive) {
    form.append('archive', payload.archive, payload.archive.name)
  } else if (payload.files) {
    for (const f of payload.files) {
      form.append('files', f, f.name)
    }
  }
  if (payload.tableNameOverrides && Object.keys(payload.tableNameOverrides).length > 0) {
    form.append('table_name_overrides_json', JSON.stringify(payload.tableNameOverrides))
  }

  const url = resolveApiUrl(`/api/dataspaces/${encodeURIComponent(spaceId)}/ingest`)
  const token = getToken()

  // 传了 onProgress：用 XHR（fetch spec 不支持 upload progress 事件）
  if (onProgress) {
    return new Promise<DataSpaceIngestResponse>((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', url)
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
      xhr.withCredentials = true
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100))
      }
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          try { resolve(JSON.parse(xhr.responseText)) }
          catch { reject(new Error('响应解析失败')) }
        } else {
          reject(new Error(xhr.responseText || `上传失败 (HTTP ${xhr.status})`))
        }
      }
      xhr.onerror = () => reject(new Error('网络错误'))
      xhr.ontimeout = () => reject(new Error('上传超时'))
      xhr.send(form)
    })
  }

  // 没传 onProgress：保持原 fetch 路径
  const headers: Record<string, string> = {}
  if (token) headers['Authorization'] = `Bearer ${token}`
  const res = await fetch(url, { method: 'POST', body: form, headers, credentials: 'include' })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `上传失败 (HTTP ${res.status})`)
  }
  return res.json()
}


export async function getDataSpaceTaskStatus(
  spaceId: string,
  taskId: string,
): Promise<DataSpaceTaskInfo> {
  return request(
    `/api/dataspaces/${encodeURIComponent(spaceId)}/ingest_status?task_id=${encodeURIComponent(taskId)}`,
  )
}


export async function rebuildDataSpaceKB(
  spaceId: string,
): Promise<DataSpaceBuildKBResponse> {
  return request(`/api/dataspaces/${encodeURIComponent(spaceId)}/build_kb`, {
    method: 'POST',
  })
}


export async function getDataSpaceGraph(
  spaceId: string,
): Promise<DataSpaceGraphResponse> {
  return request(`/api/dataspaces/${encodeURIComponent(spaceId)}/graph`)
}

export async function attachDataSpaceToSession(
  sessionId: string,
  dataspaceId: string | null,
): Promise<SessionAttachDataspaceResponse> {
  return request(
    `/api/sessions/${encodeURIComponent(sessionId)}/attach-dataspace`,
    {
      method: 'POST',
      body: JSON.stringify({ dataspace_id: dataspaceId }),
    },
  )
}

