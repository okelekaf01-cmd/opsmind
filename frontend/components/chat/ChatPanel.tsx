'use client'

import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { getMessages }        from '@/lib/api'
import { useAppContext, useMessages } from '@/lib/context'
import type { StreamingState } from '@/components/chat/StreamingMessage'
import { MessageBubble }      from '@/components/chat/MessageBubble'
import { StreamingMessage }   from '@/components/chat/StreamingMessage'
import { MessageSkeleton }    from '@/components/chat/MessageSkeleton'

interface ChatPanelProps {
  streaming:    StreamingState | null
  onRetry:      () => void
}

export function ChatPanel({ streaming, onRetry }: ChatPanelProps) {
  const { state, dispatch } = useAppContext()
  const { activeSessionId } = state
  const messages            = useMessages(activeSessionId ?? '')
  const bottomRef           = useRef<HTMLDivElement>(null)
  const [isLoading, setIsLoading] = useState(false)

  // 切换会话时拉取历史消息
  useEffect(() => {
    if (!activeSessionId) return
    setIsLoading(true)
    getMessages(activeSessionId)
      .then(res => dispatch({ type: 'SET_MESSAGES', sessionId: activeSessionId, messages: res.messages }))
      .catch(() => {})
      .finally(() => setIsLoading(false))
  }, [activeSessionId, dispatch])

  // 新消息到达时滚动到底部
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, streaming?.content])

  // ── 骨架屏（会话切换加载中）────────────────────────────────
  if (isLoading) return <MessageSkeleton />

  // ── 空状态 ────────────────────────────────────────────────
  if (!activeSessionId) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        style={{
          flex:           1,
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          flexDirection:  'column',
          gap:            '12px',
          color:          'var(--text-muted)',
          fontSize:       '14px',
        }}
      >
        <span style={{ fontSize: '40px' }}>💬</span>
        <span>从左侧选择或新建对话</span>
      </motion.div>
    )
  }

  if (messages.length === 0 && !streaming) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        style={{
          flex:           1,
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          flexDirection:  'column',
          gap:            '10px',
          color:          'var(--text-muted)',
          fontSize:       '14px',
        }}
      >
        <span style={{ fontSize: '40px' }}>🔍</span>
        <span>上传数据文件，然后输入你的问题</span>
      </motion.div>
    )
  }

  return (
    <div style={{
      flex:          1,
      overflowY:     'auto',
      padding:       '20px 24px',
      display:       'flex',
      flexDirection: 'column',
      gap:           '16px',
    }}>
      <AnimatePresence initial={false}>
        {messages.map(msg => (
          <motion.div
            key={msg.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.25 }}
          >
            <MessageBubble message={msg} />
          </motion.div>
        ))}
      </AnimatePresence>

      {streaming && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
        >
          <StreamingMessage {...streaming} onRetry={onRetry} />
        </motion.div>
      )}

      <div ref={bottomRef} />
    </div>
  )
}
