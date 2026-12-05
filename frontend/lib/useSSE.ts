/**
 * SSE helper built on top of @microsoft/fetch-event-source.
 *
 * - POST body is supported
 * - Liveness timer: if no frame arrives within 90s (backend sends keepalive
 *   every 10s), the connection is considered dead → abort + notify caller.
 *   The 90s window tolerates long single-round LLM thinking (30–40s) without
 *   false-positive disconnects.
 * - No automatic reconnect: caller decides whether to retry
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

export type QueryMode = 'auto' | 'ask' | 'investigate'

const LIVENESS_TIMEOUT_MS = 90_000   // 90s — backend keepalive interval is 10s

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
  | { event: 'db_query_export'; data: DBQueryExport }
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
    modelPreset:  string = 'fast',
    mode:         QueryMode = 'auto',
    collaboration?: import('@/lib/collaboration-api').CollaborationInput,
  ): void => {
    // Liveness timer: reset on every frame, fire if silent for 45s
    let livenessTimer: ReturnType<typeof setTimeout> | null = null

    const resetLiveness = () => {
      if (livenessTimer !== null) clearTimeout(livenessTimer)
      livenessTimer = setTimeout(() => {
        // No frame received for LIVENESS_TIMEOUT_MS — connection is dead
        opts.onError('连接已断开，请重新发送消息')
        opts.onDone()
        abortController.abort()
      }, LIVENESS_TIMEOUT_MS)
    }

    const clearLiveness = () => {
      if (livenessTimer !== null) {
        clearTimeout(livenessTimer)
        livenessTimer = null
      }
    }

    // Internal abort controller so the liveness timer can abort independently
    // of the caller's signal
    const abortController = new AbortController()
    let intentionalAbort = false
    let rejected = false
    signal.addEventListener('abort', () => {
      intentionalAbort = true
      clearLiveness()
      abortController.abort()
    })

    fetchEventSource(resolveApiUrl('/api/chat/stream'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
      body: JSON.stringify({ session_id: sessionId, query, model_preset: modelPreset, mode, collaboration }),
      signal: abortController.signal,
      openWhenHidden: true,

      async onopen(res) {
        if (!res.ok) {
          rejected = true
          const body = await res.json().catch(() => ({}))
          opts.onError(typeof body.detail === 'string' ? body.detail : `HTTP ${res.status}`)
          opts.onDone()
          throw new Error(`HTTP ${res.status}`)
        }
        resetLiveness()   // start timer once connection is open
      },

      onmessage(ev: EventSourceMessage) {
        resetLiveness()   // any frame (including keepalive) resets the timer

        const eventType = ev.event as SSEMessage['event']
        if (!eventType) return

        // keepalive is a server-side heartbeat — reset timer but don't forward
        if (eventType === ('keepalive' as SSEMessage['event'])) return

        let parsed: unknown
        try {
          parsed = JSON.parse(ev.data)
        } catch {
          return
        }

        opts.onMessage({ event: eventType, data: parsed } as SSEMessage)

        if (eventType === 'done') {
          clearLiveness()
          opts.onDone()
          // 主动 abort 避免 @microsoft/fetch-event-source 在服务端关闭流后
          // 自动重连发起第二个 POST（会撞上 _ACTIVE_CHAT_SESSIONS 锁返回 409，
          // 干扰 finalize 已经写入的 streaming buffer）
          abortController.abort()
        }
      },

      onerror(err) {
        clearLiveness()
        if (rejected) throw err

        // AbortError 三种来源：
        //   1) intentionalAbort=true：用户点 Stop → 直接 return 静默（让上层处理结果）
        //   2) Next.js 路由切换 / 组件 unmount：浏览器取消 fetch 抛 AbortError
        //   3) 浏览器后台切标签页：同样抛 AbortError
        // 第 2、3 两种情况，用户已离开聊天界面或在切换中，弹"连接已断开"反而吓人。
        // 关键：throw err 阻止 @microsoft/fetch-event-source 自动重连（避免新 POST 撞 409 锁），
        // 但不调用 onError / onDone（不污染 streaming 状态，用户切回可继续看完结果）。
        if ((err as Error)?.name === 'AbortError') {
          if (intentionalAbort) return
          throw err
        }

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
