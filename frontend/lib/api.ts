/**
 * lib/api.ts — 封装所有 fetch 调用（非流式）
 * 流式 SSE 由 lib/useSSE.ts 单独处理
 */

import type {
  Session,
  SessionListResponse,
  CreateSessionResponse,
  UploadResponse,
  HistoryResponse,
  SystemStatus,
  TableMeltConfig,
} from '@/types'

const BASE = ''   // next.config.ts 的 rewrite 已将 /api/* 代理到 FastAPI

async function request<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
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

// ── 系统设置 ──────────────────────────────────────────────────

export async function updateChartsPath(path: string): Promise<{ success: boolean; path: string }> {
  return request('/api/settings/charts-path', {
    method: 'PATCH',
    body: JSON.stringify({ path }),
  })
}

export async function getStatus(): Promise<SystemStatus> {
  return request('/api/status')
}

// ── 文件上传 ──────────────────────────────────────────────────

export async function uploadFile(
  file: File,
  sessionId: string,
): Promise<UploadResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('session_id', sessionId)

  const res = await fetch('/api/files/upload', {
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
