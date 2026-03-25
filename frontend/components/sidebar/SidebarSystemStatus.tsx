'use client'

import { useEffect, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { ChevronRight, Activity } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { getStatus } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { cn } from '@/lib/utils'
import type { SystemStatus } from '@/types'

const STATE_STYLE: Record<string, { label: string; color: string }> = {
  success:      { label: '就绪',   color: 'var(--success)' },
  idle:         { label: '空闲',   color: 'var(--text-muted)' },
  processing:   { label: '处理中', color: 'var(--brand)' },
  waiting_file: { label: '等待文件', color: 'var(--warning)' },
  error:        { label: '错误',   color: 'var(--error)' },
}

export function SidebarSystemStatus({ defaultOpen = false }: { defaultOpen?: boolean } = {}) {
  const { state } = useAppContext()
  const { activeSessionId } = state

  const [isOpen,  setIsOpen]  = useState(defaultOpen)
  const [status,  setStatus]  = useState<SystemStatus | null>(null)

  useEffect(() => {
    if (!isOpen || !activeSessionId) return
    let cancelled = false

    const fetch_ = () =>
      getStatus(activeSessionId)
        .then(s => { if (!cancelled) setStatus(s) })
        .catch(() => {})

    fetch_()
    const id = setInterval(fetch_, 5000)
    return () => { cancelled = true; clearInterval(id) }
  }, [isOpen, activeSessionId])

  const stateInfo = STATUS_STYLE(status?.state)

  return (
    <section className="px-3 py-2">
      <button
        onClick={() => setIsOpen(p => !p)}
        className="flex w-full items-center gap-2 text-left text-[11px] font-semibold uppercase tracking-widest text-[var(--text-muted)] transition-colors hover:text-[var(--text)] focus-visible:outline-none"
      >
        <Activity className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">系统状态</span>
        <ChevronRight className={cn('h-3 w-3 shrink-0 transition-transform duration-200', isOpen && 'rotate-90')} />
      </button>

      <AnimatePresence initial={false}>
        {isOpen && (
          <motion.div
            key="system-status"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            className="overflow-hidden"
          >
            <div className="mt-2 space-y-1.5">
              {status ? (
                <>
                  <StatusRow label="状态">
                    <span className="flex items-center gap-1.5">
                      <span className="h-1.5 w-1.5 rounded-full shrink-0"
                        style={{ background: stateInfo.color }} />
                      <span className="text-[12px]" style={{ color: stateInfo.color }}>
                        {stateInfo.label}
                      </span>
                    </span>
                  </StatusRow>
                  <StatusRow label="消息数">
                    <Badge variant="outline"
                      className="text-[11px] px-1.5 py-0 border-[var(--border)] text-[var(--text-muted)]">
                      {status.message_count}
                    </Badge>
                  </StatusRow>
                  {status.intent && (
                    <StatusRow label="当前意图">
                      <Badge variant="outline"
                        className="text-[11px] px-1.5 py-0 border-[var(--brand)] text-[var(--brand)]">
                        {status.intent}
                      </Badge>
                    </StatusRow>
                  )}
                  {status.file_path && (
                    <StatusRow label="数据文件">
                      <span className="text-[11px] text-[var(--success)] truncate max-w-[100px]"
                        title={status.file_path}>
                        ✓ 已加载
                      </span>
                    </StatusRow>
                  )}
                </>
              ) : (
                <p className="text-[11px] text-[var(--text-muted)] py-1">加载中...</p>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}

function StatusRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2 py-0.5">
      <span className="text-[11px] text-[var(--text-muted)] shrink-0">{label}</span>
      {children}
    </div>
  )
}

function STATUS_STYLE(state?: string | null) {
  if (!state) return { label: '—', color: 'var(--text-muted)' }
  return STATE_STYLE[state] ?? { label: state, color: 'var(--text-muted)' }
}
