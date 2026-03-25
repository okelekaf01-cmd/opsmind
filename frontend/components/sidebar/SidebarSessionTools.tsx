'use client'

import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { ChevronRight, Trash2, Download, MessagesSquare } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { clearSessionMessages } from '@/lib/api'
import { useAppContext, useMessages } from '@/lib/context'
import { cn } from '@/lib/utils'

export function SidebarSessionTools({ defaultOpen = false }: { defaultOpen?: boolean } = {}) {
  const { state, dispatch } = useAppContext()
  const { activeSessionId, sessions } = state
  const messages = useMessages(activeSessionId ?? '')

  const [isOpen,      setIsOpen]      = useState(defaultOpen)
  const [isConfirming, setIsConfirming] = useState(false)

  // 清空对话（仅清当前会话消息，不删除会话本身）
  const handleClear = async () => {
    if (!activeSessionId) return
    if (!isConfirming) {
      setIsConfirming(true)
      setTimeout(() => setIsConfirming(false), 3000)
      return
    }
    try {
      await clearSessionMessages(activeSessionId)
    } catch {
      setIsConfirming(false)
      return
    }
    dispatch({ type: 'SET_MESSAGES', sessionId: activeSessionId, messages: [] })
    setIsConfirming(false)
  }

  // 导出为 .txt（纯前端）
  const handleExport = () => {
    if (!activeSessionId || messages.length === 0) return

    const sessionName =
      sessions.find(s => s.id === activeSessionId)?.name ?? activeSessionId

    const lines = messages.map(m => {
      const who = m.role === 'user' ? '用户' : 'OpsMind'
      return `[${m.timestamp}] ${who}\n${m.content}`
    })

    const content = [
      `对话记录：${sessionName}`,
      `导出时间：${new Date().toLocaleString('zh-CN')}`,
      '─'.repeat(40),
      ...lines,
    ].join('\n\n')

    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
    const url  = URL.createObjectURL(blob)
    const a    = Object.assign(document.createElement('a'), {
      href: url,
      download: `${sessionName}.txt`,
    })
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }

  return (
    <section className="px-3 py-2">
      <button
        onClick={() => setIsOpen(p => !p)}
        className="flex w-full items-center gap-2 text-left text-[11px] font-semibold uppercase tracking-widest text-[var(--text-muted)] transition-colors hover:text-[var(--text)] focus-visible:outline-none"
      >
        <MessagesSquare className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">对话管理</span>
        <ChevronRight
          className={cn(
            'h-3 w-3 shrink-0 transition-transform duration-200',
            isOpen && 'rotate-90',
          )}
        />
      </button>

      <AnimatePresence initial={false}>
        {isOpen && (
          <motion.div
            key="session-tools"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            className="overflow-hidden"
          >
            <div className="mt-2 flex flex-col gap-1.5">
              {/* 清空对话 — 两次点击确认 */}
              <Button
                variant="ghost"
                size="sm"
                onClick={handleClear}
                disabled={!activeSessionId || messages.length === 0}
                className={cn(
                  'h-8 w-full justify-start gap-2 text-[12px] transition-all',
                  isConfirming
                    ? 'border border-[var(--error)] text-[var(--error)] hover:bg-[rgba(248,113,113,0.1)]'
                    : 'text-[var(--text-muted)] hover:bg-[var(--surface-high)] hover:text-[var(--text)]',
                )}
              >
                <Trash2 className="h-3.5 w-3.5" />
                {isConfirming ? '再次点击确认清空' : '清空对话'}
              </Button>

              {/* 导出记录 */}
              <Button
                variant="ghost"
                size="sm"
                onClick={handleExport}
                disabled={messages.length === 0}
                className="h-8 w-full justify-start gap-2 text-[12px] text-[var(--text-muted)] hover:bg-[var(--surface-high)] hover:text-[var(--text)]"
              >
                <Download className="h-3.5 w-3.5" />
                导出记录
              </Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}
