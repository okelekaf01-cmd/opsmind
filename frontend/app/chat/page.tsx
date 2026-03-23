'use client'

import { useCallback, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { useAppContext }                  from '@/lib/context'
import { useSSE }                         from '@/lib/useSSE'
import type { ChartItem, TableItem, ToolCall } from '@/types'
import { ChatPanel }                      from '@/components/chat/ChatPanel'
import { MessageInput }                   from '@/components/chat/MessageInput'
import { StatusBar }                      from '@/components/chat/StatusBar'
import type { StreamingState }            from '@/components/chat/StreamingMessage'

// ── helpers ───────────────────────────────────────────────────

function nowHHMM() {
  const d = new Date()
  return `${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}`
}

const EMPTY_STREAMING: StreamingState = {
  content: '',
  tools:   [],
  charts:  [],
  tables:  [],
  error:   false,
}

// ── Page ──────────────────────────────────────────────────────

export default function ChatPage() {
  const { state, dispatch } = useAppContext()
  const { send }            = useSSE()

  const [streaming,     setStreaming]     = useState<StreamingState | null>(null)
  const [currentQuery,  setCurrentQuery]  = useState('')
  const abortRef = useRef<AbortController | null>(null)

  // 镜像 streaming 状态，供 finalize 在 updater 外部同步读取
  const streamingRef = useRef<StreamingState | null>(null)
  streamingRef.current = streaming

  // 标识当前正在流式的会话（防止跨会话污染）
  const streamingSessionRef = useRef<string | null>(null)

  // ── 发送消息 ─────────────────────────────────────────────────
  const handleSend = useCallback((query: string) => {
    const sid = state.activeSessionId
    // streaming 为 null 或处于 error 态时允许发送（error 态发送按钮可见但旧代码会静默拦截）
    if (!sid) return
    if (streaming !== null && !streaming.error) return
    // 清除上一次的 error 态，避免 StreamingMessage 遗留
    if (streaming?.error) setStreaming(null)

    setCurrentQuery(query)
    streamingSessionRef.current = sid

    // 1. 添加用户消息到 context
    dispatch({
      type: 'ADD_MESSAGE',
      message: {
        id:         crypto.randomUUID(),
        session_id: sid,
        role:       'user',
        content:    query,
        timestamp:  nowHHMM(),
      },
    })

    // 2. 初始化流式状态
    setStreaming({ ...EMPTY_STREAMING })
    dispatch({ type: 'SET_STREAMING', isStreaming: true })

    // 3. 发起 SSE
    const ac = new AbortController()
    abortRef.current = ac

    send(
      sid,
      query,
      {
        onMessage(msg) {
          if (streamingSessionRef.current !== sid) return
          setStreaming(prev => {
            if (!prev) return prev
            switch (msg.event) {
              case 'token':
                return { ...prev, content: prev.content + msg.data.content }

              case 'intent': {
                // 降级方案：根据 intent 合成工具调用列表
                const toolName: string =
                  msg.data.primary === 'DATA'
                    ? 'analyze_data'
                    : 'query_knowledge_base'
                return {
                  ...prev,
                  intent: msg.data.primary,
                  logic:  msg.data.logic,
                  domain: msg.data.domain,
                  tools:  [{ name: toolName, status: 'running' as const }],
                }
              }

              case 'charts':
                return { ...prev, charts: msg.data.files as ChartItem[] }

              case 'tables':
                return { ...prev, tables: msg.data.files as TableItem[] }

              default:
                return prev
            }
          })
        },

        onDone() {
          finalize(sid)
        },

        onError() {
          setStreaming(prev => prev ? { ...prev, error: true } : prev)
          dispatch({ type: 'SET_STREAMING', isStreaming: false })
        },
      },
      ac.signal,
    )
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.activeSessionId, streaming, dispatch, send])

  // ── 流式完成 → 写入 context ──────────────────────────────────
  const finalize = useCallback((sid: string) => {
    const prev = streamingRef.current
    if (!prev) return

    const tools: ToolCall[] = prev.tools.map(t =>
      t.status === 'running' ? { ...t, status: 'done' as const } : t
    )

    // 先用 flushSync 同步清除 streaming，确保 StreamingMessage 先从 DOM 移除，
    // 再向 context 添加 MessageBubble，防止两者同时渲染导致答案重复
    flushSync(() => setStreaming(null))
    dispatch({
      type: 'ADD_MESSAGE',
      message: {
        id:         crypto.randomUUID(),
        session_id: sid,
        role:       'assistant',
        content:    prev.content,
        timestamp:  nowHHMM(),
        intent:     prev.intent as 'RAG' | 'DATA' | 'MIXED' | undefined,
        logic:      prev.logic,
        domain:     prev.domain,
        tools:      tools.length > 0 ? tools : undefined,
        charts:     prev.charts.length > 0 ? prev.charts : undefined,
        tables:     prev.tables.length > 0 ? prev.tables : undefined,
      },
    })
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
  }, [dispatch])

  // ── 停止生成 ─────────────────────────────────────────────────
  const handleStop = useCallback(() => {
    abortRef.current?.abort()
    setStreaming(prev => prev ? { ...prev, error: true } : prev)
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
  }, [dispatch])

  // ── 重新发送 ─────────────────────────────────────────────────
  const handleRetry = useCallback(() => {
    setStreaming(null)
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
    if (currentQuery) {
      // 等本轮渲染后重发，避免 streaming 状态竞争
      setTimeout(() => handleSend(currentQuery), 0)
    }
  }, [currentQuery, handleSend, dispatch])

  const isStreaming = streaming !== null && !streaming.error

  return (
    <div style={{
      flex:          1,
      display:       'flex',
      flexDirection: 'column',
      overflow:      'hidden',
    }}>
      <StatusBar />
      <ChatPanel
        streaming={streaming}
        onRetry={handleRetry}
      />
      <MessageInput
        isStreaming={isStreaming}
        disabled={!state.activeSessionId}
        onSend={handleSend}
        onStop={handleStop}
      />
    </div>
  )
}
