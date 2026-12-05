import { request } from '@/lib/api'
import type { AssistantResponseBlock } from '@/types'

export type WorkKind = 'query' | 'chart' | 'dashboard'
export interface WorkReference { kind: WorkKind | 'draft' | 'result'; id: string; revision: number }
export interface SharedDraft {
  id: string; session_id: string; kind: WorkKind; revision: number; status: string; author: string
  base: WorkReference | null; definition: Record<string, unknown>; parameters: Record<string, unknown>
}
export interface Review { draft_id: string; revision: number; action: 'apply' | 'run' | 'reject'; confirm_semantics?: boolean }
export interface CollaborationInput { request_key: string; expected_revision: number; focus?: WorkReference; review?: Review }
export interface CollaborationState {
  revision: number; state: { focus?: WorkReference }; drafts: SharedDraft[]
  turns: { id: string; status: string; delivery: string; error?: string; input: { query: string }; output: { response: string; response_blocks: AssistantResponseBlock[] } | null }[]
}
export function collaborationApi(project: string, session: string) {
  const base = `/api/data-projects/${encodeURIComponent(project)}/workspace/conversations/${encodeURIComponent(session)}`
  return {
    state: () => request<CollaborationState>(base),
    save: (draft: SharedDraft) => request<SharedDraft>(`${base}/drafts/${draft.id}`, {
      method: 'PUT', body: JSON.stringify({ kind: draft.kind, definition: draft.definition, parameters: draft.parameters,
        base: draft.base, expected_revision: draft.revision }),
    }),
    create: (kind: WorkKind, definition: Record<string, unknown>, reference: WorkReference, parameters = {}) =>
      request<SharedDraft>(`${base}/drafts`, { method: 'POST', body: JSON.stringify({ kind, definition, base: reference, parameters }) }),
  }
}
