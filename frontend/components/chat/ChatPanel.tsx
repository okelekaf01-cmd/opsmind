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
  const activeUploadedFile =
    activeSessionId ? state.uploadedFiles[activeSessionId] ?? null : null
  const containerRef        = useRef<HTMLDivElement>(null)
  const bottomRef           = useRef<HTMLDivElement>(null)
  const shouldAutoScrollRef = useRef(true)
  const previousLastMessageIdRef = useRef<string | null>(null)
  const previousStreamingVisibleRef = useRef(false)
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
    const latestMessage = messages[messages.length - 1]
    const latestMessageId =
      latestMessage && (typeof latestMessage.id === 'string' || typeof latestMessage.id === 'number')
        ? String(latestMessage.id)
        : null
    const userJustSent =
      latestMessage?.role === 'user' &&
      latestMessageId !== null &&
      latestMessageId !== previousLastMessageIdRef.current
    const streamingJustStarted = Boolean(streaming) && !previousStreamingVisibleRef.current

    if (userJustSent || streamingJustStarted) {
      shouldAutoScrollRef.current = true
    }

    if (!shouldAutoScrollRef.current) {
      previousLastMessageIdRef.current = latestMessageId
      previousStreamingVisibleRef.current = Boolean(streaming)
      return
    }

    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
    previousLastMessageIdRef.current = latestMessageId
    previousStreamingVisibleRef.current = Boolean(streaming)
  }, [messages, streaming, streaming?.content, streaming?.preprocessingIssues, streaming?.dbQueryExport, streaming?.blocks, streaming?.charts.length, streaming?.tables.length])

  useEffect(() => {
    shouldAutoScrollRef.current = true
    previousLastMessageIdRef.current = null
    previousStreamingVisibleRef.current = false
    requestAnimationFrame(() => {
      bottomRef.current?.scrollIntoView({ behavior: 'auto', block: 'end' })
    })
  }, [activeSessionId])

  const handleScroll = () => {
    const el = containerRef.current
    if (!el) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    shouldAutoScrollRef.current = distanceFromBottom < 120
  }

  if (isLoading && messages.length === 0 && !streaming) return <MessageSkeleton />

  if (!activeSessionId) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.38, ease: [0.16, 1, 0.3, 1] }}
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '32px 24px 20px',
        }}
      >
        <EmptyHome
          title="准备好了，随时开始"
          subtitle="先从左侧选择一个对话，或新建一个新的工作台。"
          pills={[
            { label: '制度流程问答', tone: 'neutral' },
            { label: '上传数据分析', tone: 'neutral' },
            { label: '多轮上下文', tone: 'neutral' },
          ]}
        />
      </motion.div>
    )
  }

  if (messages.length === 0 && !streaming) {
    return (
      <motion.div
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.42, ease: [0.16, 1, 0.3, 1] }}
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '40px 24px 28px',
        }}
      >
        <EmptyHome
          title={activeUploadedFile ? '数据就绪，开始分析吧' : '准备好了，随时开始'}
          subtitle={
            activeUploadedFile
              ? `当前对话已附带 ${activeUploadedFile.name}，你可以直接提问趋势、对比、异常和结构问题。`
              : '可以直接问制度流程、业务问题，或先附带一份数据表开始分析。'
          }
          pills={[
            { label: '公司知识库', tone: 'brand' },
            { label: '数据分析', tone: activeUploadedFile ? 'success' : 'neutral' },
            ...(activeUploadedFile
              ? [{ label: `${activeUploadedFile.rows.toLocaleString()} 行数据已附带`, tone: 'success' as const }]
              : []),
          ]}
        />
      </motion.div>
    )
  }

  return (
    <div
      ref={containerRef}
      onScroll={handleScroll}
      style={{
        flex:      1,
        overflowY: 'auto',
        padding:   '32px 24px 12px',
      }}
    >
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
            <StreamingMessage {...streaming} sessionId={activeSessionId ?? undefined} onRetry={onRetry} />
          </motion.div>
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  )
}

function EmptyHome({
  title,
  subtitle,
  pills,
}: {
  title: string
  subtitle: string
  pills: Array<{ label: string; tone: 'brand' | 'success' | 'neutral' }>
}) {
  return (
    <div
      style={{
        width: '100%',
        maxWidth: '900px',
        minHeight: '100%',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
      }}
    >
      <div
        style={{
          position: 'relative',
          width: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '22px',
          textAlign: 'center',
          padding: '40px 12px 56px',
        }}
      >
        <motion.div
          aria-hidden
          initial={{ opacity: 0, scale: 0.96 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
          style={{
            position: 'absolute',
            inset: '18% 12% auto',
            height: '240px',
            borderRadius: '999px',
            background: 'radial-gradient(circle, color-mix(in srgb, var(--brand) 12%, transparent) 0%, transparent 68%)',
            filter: 'blur(18px)',
            pointerEvents: 'none',
          }}
        />

        <motion.div
          initial={{ opacity: 0, y: 18 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.42, delay: 0.04, ease: [0.16, 1, 0.3, 1] }}
          style={{
            position: 'relative',
            zIndex: 1,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: '14px',
          }}
        >
          <div
            style={{
              maxWidth: '780px',
              fontFamily: 'var(--font-red-hat-display)',
              fontSize: 'clamp(38px, 7vw, 64px)',
              lineHeight: 1.06,
              fontWeight: 600,
              letterSpacing: '-0.05em',
              color: 'var(--text-bright)',
              textWrap: 'balance',
            }}
          >
            {title}
          </div>

          <div
            style={{
              maxWidth: '620px',
              fontSize: '15px',
              lineHeight: 1.8,
              color: 'var(--text-muted)',
              textWrap: 'balance',
            }}
          >
            {subtitle}
          </div>
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.36, delay: 0.12, ease: [0.16, 1, 0.3, 1] }}
          style={{
            position: 'relative',
            zIndex: 1,
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'center',
            gap: '10px',
            maxWidth: '760px',
          }}
        >
          {pills.map(pill => (
            <div
              key={pill.label}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '8px',
                borderRadius: '999px',
                padding: '11px 18px',
                fontSize: '14px',
                fontWeight: 600,
                color:
                  pill.tone === 'brand'
                    ? 'var(--text-bright)'
                    : pill.tone === 'success'
                    ? 'var(--text-bright)'
                    : 'var(--text)',
                background:
                  pill.tone === 'brand'
                    ? 'color-mix(in srgb, var(--brand) 11%, transparent)'
                    : pill.tone === 'success'
                    ? 'rgba(52,211,153,0.1)'
                    : 'rgba(255,255,255,0.035)',
                border:
                  pill.tone === 'brand'
                    ? '1px solid color-mix(in srgb, var(--brand) 18%, transparent)'
                    : pill.tone === 'success'
                    ? '1px solid rgba(52,211,153,0.18)'
                    : '1px solid var(--layer-border)',
                boxShadow: '0 10px 40px rgba(0,0,0,0.04)',
                backdropFilter: 'blur(12px)',
              }}
            >
              <span
                style={{
                  width: '7px',
                  height: '7px',
                  borderRadius: '50%',
                  background:
                    pill.tone === 'brand'
                      ? 'var(--brand)'
                      : pill.tone === 'success'
                      ? 'var(--success)'
                      : 'var(--text-subtle)',
                  flexShrink: 0,
                }}
              />
              <span>{pill.label}</span>
            </div>
          ))}
        </motion.div>
      </div>
    </div>
  )
}
