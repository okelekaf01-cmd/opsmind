/**
 * dev-mock/mockContext.ts
 *
 * 开发专用 mock — C 在 B 交付 AppContext 前用于独立开发 FileUploadZone。
 * 禁止进入主分支（feature/chart-viewer 合并时删除此文件）。
 */

// ── 与 B 约定的最终类型（与 types/index.ts 保持一致后替换） ──────────────────

export interface FileInfo {
  name:      string
  rows:      number
  columns:   number
  sessionId: string
}

export interface MockAppState {
  activeSessionId: string | null
  isStreaming:     boolean
  uploadedFile:    FileInfo | null
}

export interface MockAppDispatch {
  setUploadedFile:   (file: FileInfo | null) => void
  setActiveSession:  (id: string) => void
  setIsStreaming:    (v: boolean) => void
}

// ── 默认 mock 数据 ────────────────────────────────────────────────────────────

export const mockState: MockAppState = {
  activeSessionId: 'dev-session-001',
  isStreaming:     false,
  uploadedFile: {
    name:      'sales.xlsx',
    rows:      1200,
    columns:   8,
    sessionId: 'dev-session-001',
  },
}

export const mockDispatch: MockAppDispatch = {
  setUploadedFile:  (file) => console.log('[mock] setUploadedFile', file),
  setActiveSession: (id)   => console.log('[mock] setActiveSession', id),
  setIsStreaming:   (v)    => console.log('[mock] setIsStreaming', v),
}
