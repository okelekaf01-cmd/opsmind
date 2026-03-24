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

  useEffect(() => {
    if (!activeSessionId) return
    setIsLoading(true)
    getMessages(activeSessionId)
      .then(res => dispatch({ type: 'SET_MESSAGES', sessionId: activeSessionId, messages: res.messages }))
      .catch(() => {})
      .finally(() => setIsLoading(false))
  }, [activeSessionId, dispatch])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length, streaming?.content])

  if (isLoading && messages.length === 0 && !streaming) return <MessageSkeleton />

  if (!activeSessionId) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        style={{
          flex:           1,
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          flexDirection:  'column',
          gap:            '6px',
        }}
      >
        <span style={{ fontSize: '15px', color: 'var(--text-muted)', fontWeight: 500 }}>
          从左侧选择或新建对话
        </span>
      </motion.div>
    )
  }

  if (messages.length === 0 && !streaming) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        style={{
          flex:           1,
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          flexDirection:  'column',
          gap:            '10px',
        }}
      >
        <span style={{
          fontSize:      '24px',
          fontWeight:    600,
          color:         'var(--text-bright)',
          letterSpacing: '-0.03em',
          fontFamily:    'var(--font-red-hat-display)',
        }}>
          有什么我可以帮你的？
        </span>
        <span style={{ fontSize: '14px', color: 'var(--text-muted)' }}>
          上传数据文件，然后输入你的问题
        </span>
      </motion.div>
    )
  }

  return (
    <div style={{
      flex:      1,
      overflowY: 'auto',
      padding:   '32px 24px 12px',
    }}>
      <div style={{
        maxWidth:      'var(--chat-width)',
        margin:        '0 auto',
        display:       'flex',
        flexDirection: 'column',
        gap:           '24px',
      }}>
        <AnimatePresence initial={false}>
          {messages.map(msg => (
            <motion.div
              key={msg.id}
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.22 }}
            >
              <MessageBubble message={msg} />
            </motion.div>
          ))}
        </AnimatePresence>

        {streaming && (
          <motion.div
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.18 }}
          >
            <StreamingMessage {...streaming} onRetry={onRetry} />
          </motion.div>
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  )
}
