/**
 * lib/api.ts — 封装所有 fetch 调用（非流式）
 * 流式 SSE 由 lib/useSSE.ts 单独处理
 */

import type {
  DBConnectionDraft,
  DBConnectionInfo,
  DBTestResponse,
  Session,
  SessionListResponse,
  CreateSessionResponse,
  UploadResponse,
  HistoryResponse,
  SystemStatus,
  TableMeltConfig,
  PreprocessAction,
  PreprocessIssueType,
} from '@/types'

export interface KnowledgeUploadResponse {
  success: boolean
  filename: string
  chunks_added: number
  replaced_chunks_removed: number
  total_chunks: number
  collection?: string | null
}

export interface KnowledgeDocumentInfo {
  filename: string
  size_bytes: number
  updated_at: string
}

export interface KnowledgeDocumentListResponse {
  documents: KnowledgeDocumentInfo[]
  total_chunks: number
  total_documents: number
  offset: number
  limit: number
  has_more: boolean
}

export interface DeleteKnowledgeDocumentResponse {
  success: boolean
  filename: string
  removed_chunks: number
}

export interface RemoveDBConnectionResponse {
  success: boolean
}

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, '') || 'http://127.0.0.1:8000'

export function resolveApiUrl(path: string): string {
  return `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
}

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(resolveApiUrl(path), {
    headers: { 'Content-Type': 'application/json', ...init?.headers },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(`[${res.status}] ${text}`)
  }
  return res.json() as Promise<T>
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

export async function getStatus(sessionId?: string | null): Promise<SystemStatus> {
  const query = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
  return request(`/api/status${query}`)
}

// ── 文件上传 ──────────────────────────────────────────────────

export async function uploadFile(
  file: File,
  sessionId: string,
): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('session_id', sessionId)

  const res = await fetch(resolveApiUrl('/api/files/upload'), {
    method: 'POST',
    body: form,
    // 不设 Content-Type，让浏览器自动写入 multipart boundary
  })
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(`[${res.status}] ${text}`)
  }
  return res.json() as Promise<UploadResponse>
}

export async function uploadKnowledgeDocument(
  file: File,
): Promise<KnowledgeUploadResponse> {
  const form = new FormData()
  form.append('file', file)

  const res = await fetch(resolveApiUrl('/api/kb/upload'), {
    method: 'POST',
    body: form,
  })
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText)
    throw new Error(`[${res.status}] ${text}`)
  }
  return res.json() as Promise<KnowledgeUploadResponse>
}

export async function getKnowledgeDocuments(options?: {
  q?: string
  offset?: number
  limit?: number
}): Promise<KnowledgeDocumentListResponse> {
  const params = new URLSearchParams()
  if (options?.q) params.set('q', options.q)
  if (typeof options?.offset === 'number') params.set('offset', String(options.offset))
  if (typeof options?.limit === 'number') params.set('limit', String(options.limit))
  const query = params.toString()
  return request(`/api/kb/documents${query ? `?${query}` : ''}`)
}

export async function deleteKnowledgeDocument(filename: string): Promise<DeleteKnowledgeDocumentResponse> {
  return request(`/api/kb/documents/${encodeURIComponent(filename)}`, {
    method: 'DELETE',
  })
}

export async function getDBConnection(sessionId: string): Promise<DBConnectionInfo | null> {
  return request(`/api/sessions/${sessionId}/db-connection`)
}

export async function setDBConnection(
  sessionId: string,
  payload: DBConnectionDraft,
): Promise<DBConnectionInfo> {
  return request(`/api/sessions/${sessionId}/db-connection`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function removeDBConnection(sessionId: string): Promise<RemoveDBConnectionResponse> {
  return request(`/api/sessions/${sessionId}/db-connection`, {
    method: 'DELETE',
  })
}

export async function testDBConnection(
  sessionId: string,
  payload?: DBConnectionDraft,
): Promise<DBTestResponse> {
  return request(`/api/sessions/${sessionId}/db-connection/test`, {
    method: 'POST',
    body: payload ? JSON.stringify(payload) : 'null',
  })
}
