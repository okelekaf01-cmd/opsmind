/**
 * SSE helper built on top of @microsoft/fetch-event-source.
 *
 * We keep the client-side policy intentionally simple:
 * - POST body is supported
 * - no automatic reconnect
 * - abort stays silent
 */

import {
  fetchEventSource,
  type EventSourceMessage,
} from '@microsoft/fetch-event-source'
import type {
  AgentTraceEntry,
  AssistantResponseBlock,
  ChartItem,
  PreprocessingIssues,
  TableItem,
  ToolCall,
} from '@/types'
import { resolveApiUrl } from '@/lib/api'
import { getToken } from '@/lib/auth'

export type SSEMessage =
  | { event: 'status'; data: { message: string } }
  | { event: 'tool'; data: ToolCall }
  | { event: 'agent_trace'; data: AgentTraceEntry }
  | { event: 'intent'; data: { primary: string; logic?: string; domain?: string } }
  | { event: 'token'; data: { content: string } }
  | {
      event: 'blocks'
      data:
        | AssistantResponseBlock[]
        | {
            blocks?: AssistantResponseBlock[]
            responseBlocks?: AssistantResponseBlock[]
            response_blocks?: AssistantResponseBlock[]
          }
    }
  | {
      event: 'response_blocks'
      data:
        | AssistantResponseBlock[]
        | {
            blocks?: AssistantResponseBlock[]
            responseBlocks?: AssistantResponseBlock[]
            response_blocks?: AssistantResponseBlock[]
          }
    }
  | { event: 'charts'; data: { files: ChartItem[] } }
  | { event: 'tables'; data: { files: TableItem[] } }
  | { event: 'preprocessing_issues'; data: PreprocessingIssues }
  | { event: 'done'; data: { session_id: string } }
  | { event: 'error'; data: { message: string } }

interface UseSSEOptions {
  onMessage: (msg: SSEMessage) => void
  onDone: () => void
  onError: (err: string) => void
}

export function useSSE() {
  const send = (
    sessionId:    string,
    query:        string,
    opts:         UseSSEOptions,
    signal:       AbortSignal,
    deepThinking: boolean = false,
  ): void => {
    fetchEventSource(resolveApiUrl('/api/chat/stream'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
      body: JSON.stringify({ session_id: sessionId, query, deep_thinking: deepThinking }),
      signal,

      async onopen(res) {
        if (!res.ok) {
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

        opts.onMessage({ event: eventType, data: parsed } as SSEMessage)

        if (eventType === 'done') {
          opts.onDone()
        }
      },

      onerror(err) {
        if ((err as Error)?.name === 'AbortError') return

        if (err instanceof Error && err.message === 'HTTP 409') {
          opts.onError('当前会话仍在处理中，请稍后再试')
          throw err   // 停止重试
        }

        // 其他错误（网络抖动等）：通知用户后停止，让用户手动重试
        opts.onError('连接已断开，请重新发送消息')
        opts.onDone()   // 重置前端 loading 状态，让用户能重新发送
        throw err
      },
    })
  }

  return { send }
}
