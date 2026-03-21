'use client'

import { useEffect, useRef } from 'react'
import { getMessages }    from '@/lib/api'
import { useAppContext, useMessages } from '@/lib/context'
import type { StreamingState } from '@/components/chat/StreamingMessage'
import { MessageBubble }    from '@/components/chat/MessageBubble'
import { StreamingMessage } from '@/components/chat/StreamingMessage'

interface ChatPanelProps {
  streaming:    StreamingState | null
  onRetry:      () => void
}

export function ChatPanel({ streaming, onRetry }: ChatPanelProps) {
  const { state, dispatch } = useAppContext()
  const { activeSessionId } = state
  const messages            = useMessages(activeSessionId ?? '')
  const bottomRef           = useRef<HTMLDivElement>(null)

  // 切换会话时拉取历史消息
  useEffect(() => {
    if (!activeSessionId) return
    getMessages(activeSessionId)
      .then(res => dispatch({ type: 'SET_MESSAGES', sessionId: activeSessionId, messages: res.messages }))
      .catch(() => {})
  }, [activeSessionId, dispatch])

  // 新消息到达时滚动到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, streaming?.content])

  // ── 空状态 ────────────────────────────────────────────────
  if (!activeSessionId) {
    return (
      <div style={{
        flex:           1,
        display:        'flex',
        alignItems:     'center',
        justifyContent: 'center',
        flexDirection:  'column',
        gap:            '12px',
        color:          'var(--text-muted)',
        fontSize:       '14px',
      }}>
        <span style={{ fontSize: '36px' }}>💬</span>
        从左侧选择或新建对话
      </div>
    )
  }

  if (messages.length === 0 && !streaming) {
    return (
      <div style={{
        flex:           1,
        display:        'flex',
        alignItems:     'center',
        justifyContent: 'center',
        flexDirection:  'column',
        gap:            '10px',
        color:          'var(--text-muted)',
        fontSize:       '14px',
      }}>
        <span style={{ fontSize: '36px' }}>🔍</span>
        上传数据文件，然后输入你的问题
      </div>
    )
  }

  return (
    <div style={{
      flex:      1,
      overflowY: 'auto',
      padding:   '20px 24px',
      display:   'flex',
      flexDirection: 'column',
      gap:       '16px',
    }}>
      {messages.map(msg => (
        <MessageBubble key={msg.id} message={msg} />
      ))}

      {streaming && (
        <StreamingMessage {...streaming} onRetry={onRetry} />
      )}

      <div ref={bottomRef} />
    </div>
  )
}
