/**
 * lib/useSSE.ts — SSE 流订阅 hook
 *
 * 使用 @microsoft/fetch-event-source 替代原生 EventSource，
 * 原因：POST body 支持 + 更好的错误处理 + Windows 兼容性。
 *
 * SSE 事件顺序（固定）：
 *   status → intent → token×N → charts（可选）→ tables（可选）→ done
 *
 * 断线策略：onerror 时 throw 阻止自动重连，前端显示错误态。
 */

import {
  fetchEventSource,
  type EventSourceMessage,
} from '@microsoft/fetch-event-source'
import type {
  AgentTraceEntry,
  AssistantResponseBlock,
  ChartItem,
  DBQueryExport,
  PreprocessingIssues,
  TableItem,
  ToolCall,
} from '@/types'
import { resolveApiUrl } from '@/lib/api'
import { getToken } from '@/lib/auth'

// ── 事件类型 ──────────────────────────────────────────────────

export type SSEMessage =
  | { event: 'status';  data: { message: string } }
  | { event: 'tool';    data: ToolCall }
  | { event: 'agent_trace'; data: AgentTraceEntry }
  | { event: 'intent';  data: { primary: string; logic?: string; domain?: string } }
  | { event: 'token';   data: { content: string } }
  | { event: 'blocks'; data: AssistantResponseBlock[] | { blocks?: AssistantResponseBlock[]; responseBlocks?: AssistantResponseBlock[]; response_blocks?: AssistantResponseBlock[] } }
  | { event: 'response_blocks'; data: AssistantResponseBlock[] | { blocks?: AssistantResponseBlock[]; responseBlocks?: AssistantResponseBlock[]; response_blocks?: AssistantResponseBlock[] } }
  | { event: 'charts';  data: { files: ChartItem[] } }
  | { event: 'tables';  data: { files: TableItem[] } }
  | { event: 'preprocessing_issues'; data: PreprocessingIssues }
  | { event: 'db_query_export'; data: DBQueryExport }
  | { event: 'done';    data: { session_id: string } }
  | { event: 'error';   data: { message: string } }

interface UseSSEOptions {
  onMessage: (msg: SSEMessage) => void
  onDone:    () => void
  onError:   (err: string) => void
}

// ── Hook ──────────────────────────────────────────────────────

export function useSSE() {
  const send = (
    sessionId: string,
    query:     string,
    opts:      UseSSEOptions,
    signal:    AbortSignal,
  ): void => {
    fetchEventSource(resolveApiUrl('/api/chat/stream'), {
      method:  'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
      body:    JSON.stringify({ session_id: sessionId, query }),
      signal,

      async onopen(res) {
        if (!res.ok) {
          opts.onError(`连接失败 (HTTP ${res.status})`)
          throw new Error(`HTTP ${res.status}`)
        }
      },

      onmessage(ev: EventSourceMessage) {
        const eventType = ev.event as SSEMessage['event']
        if (!eventType) return

        let parsed: unknown
        try {
          parsed = JSON.parse(ev.data)
        } catch {
          return
        }

        // 构造强类型消息后交给调用方
        const msg = { event: eventType, data: parsed } as SSEMessage
        opts.onMessage(msg)

        if (eventType === 'done') {
          opts.onDone()
        }
      },

      onerror(err) {
        if ((err as Error)?.name === 'AbortError') return
        opts.onError('连接中断，内容可能不完整')
        throw err   // 阻止自动重连
      },
    })
  }

  return { send }
}
