'use client'

import { useEffect, useRef, useState } from 'react'
import { BookOpenText, Database, MessageSquareText, Settings, Sparkles } from 'lucide-react'
import { usePathname, useRouter } from 'next/navigation'
import { getSessions, getFileInfo } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { FileInfo } from '@/types'
import { ThemeToggle } from '@/components/ui/ThemeToggle'
import { BrandMark } from './BrandMark'
import { NewChatButton } from './NewChatButton'
import { SessionItem } from './SessionItem'

interface SidebarProps {
  onClose?: () => void
}

export function Sidebar({ onClose }: SidebarProps = {}) {
  const pathname = usePathname()
  const router = useRouter()
  const { state, dispatch } = useAppContext()
  const { sessions, activeSessionId, uploadedFile, uploadedFiles } = state
  const restoringSessions = useRef<Set<string>>(new Set())
  const [loadError, setLoadError] = useState<string | null>(null)

  const navItems = [
    { href: '/chat', label: '聊天工作台', icon: MessageSquareText },
    { href: '/data-sources', label: '数据源', icon: Database },
    { href: '/knowledge', label: '知识库', icon: BookOpenText },
    { href: '/settings', label: '系统设置', icon: Settings },
  ]

  useEffect(() => {
    let cancelled = false

    getSessions()
      .then(list => {
        if (cancelled) return
        setLoadError(null)
        dispatch({ type: 'SET_SESSIONS', sessions: list })
      })
      .catch(() => {
        if (cancelled) return
        setLoadError('后端不可用，无法加载对话列表')
      })

    return () => {
      cancelled = true
    }
  }, [dispatch])

  useEffect(() => {
    if (activeSessionId || sessions.length === 0) return
    dispatch({ type: 'SET_ACTIVE_SESSION', id: sessions[0].id })
  }, [activeSessionId, sessions, dispatch])

  useEffect(() => {
    if (!activeSessionId) return
    const session = sessions.find(s => s.id === activeSessionId)
    if (!session?.has_file) return
    if (uploadedFiles[activeSessionId] || uploadedFile?.sessionId === activeSessionId) return
    if (restoringSessions.current.has(activeSessionId)) return
    restoringSessions.current.add(activeSessionId)

    getFileInfo(activeSessionId)
      .then(res => {
        const info: FileInfo = {
          name: res.filename,
          rows: res.rows,
          columns: res.columns,
          sessionId: activeSessionId,
          preview: res.preview,
          structure: res.structure,
        }
        dispatch({ type: 'SET_UPLOADED_FILE', file: info })
      })
      .catch(() => {
        dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId })
      })
      .finally(() => {
        restoringSessions.current.delete(activeSessionId)
      })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSessionId, sessions, uploadedFiles, uploadedFile])

  return (
    <aside
      style={{
        width: '304px',
        flexShrink: 0,
        height: '100%',
        background: 'var(--surface)',
        borderRight: '1px solid var(--layer-border)',
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
        backgroundImage: 'radial-gradient(circle at top, rgba(139,83,255,0.08), transparent 22%)',
      }}
    >
      <div
        style={{
          padding: '18px 18px 14px',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px',
          flexShrink: 0,
          borderBottom: '1px solid var(--layer-border)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <BrandMark size={30} />
          <div style={{ flex: 1, minWidth: 0 }}>
            <div
              style={{
                fontFamily: 'var(--font-red-hat-display)',
                fontWeight: 700,
                fontSize: '15px',
                color: 'var(--text-bright)',
                letterSpacing: '-0.03em',
              }}
            >
              OpsMind
            </div>
            <div
              style={{
                color: 'var(--text-muted)',
                fontSize: '11px',
                marginTop: '2px',
                display: 'flex',
                alignItems: 'center',
                gap: '5px',
              }}
            >
              <Sparkles size={11} />
              智能工作台
            </div>
          </div>

          {onClose && (
            <button
              onClick={onClose}
              title="收起侧边栏"
              style={{
                background: 'none',
                border: 'none',
                color: 'var(--text-muted)',
                cursor: 'pointer',
                padding: '4px',
                lineHeight: 1,
                fontSize: '14px',
                borderRadius: 'var(--radius)',
                flexShrink: 0,
              }}
            >
              ✕
            </button>
          )}
        </div>
      </div>

      <div
        style={{
          flex: 1,
          minHeight: 0,
          overflow: 'hidden',
          padding: '12px 10px 14px',
          display: 'flex',
          flexDirection: 'column',
          gap: '14px',
        }}
      >
        <section
          style={{
            flex: 1,
            minHeight: 0,
            border: '1px solid var(--layer-border)',
            borderRadius: '16px',
            background: 'rgba(255,255,255,0.02)',
            overflow: 'hidden',
            display: 'flex',
            flexDirection: 'column',
          }}
        >
          <div
            style={{
              padding: '10px 10px 0',
              display: 'grid',
              gap: '6px',
            }}
          >
            {navItems.map(item => {
              const Icon = item.icon
              const active = pathname === item.href
              return (
                <button
                  key={item.href}
                  onClick={() => {
                    router.push(item.href)
                    onClose?.()
                  }}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: '10px',
                    borderRadius: '12px',
                    border: active
                      ? '1px solid color-mix(in srgb, var(--brand) 28%, transparent)'
                      : '1px solid transparent',
                    background: active
                      ? 'color-mix(in srgb, var(--brand) 10%, transparent)'
                      : 'transparent',
                    color: active ? 'var(--text-bright)' : 'var(--text)',
                    padding: '10px 12px',
                    cursor: 'pointer',
                    textAlign: 'left',
                    transition: 'all 0.16s ease',
                  }}
                >
                  <Icon size={15} />
                  <span style={{ fontSize: '13px', fontWeight: 600 }}>{item.label}</span>
                </button>
              )
            })}
          </div>

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              padding: '14px 14px 8px',
              color: 'var(--text-bright)',
              fontSize: '13px',
              fontWeight: 700,
              letterSpacing: '-0.01em',
            }}
          >
            <span>对话列表</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span style={{ color: 'var(--text-muted)', fontSize: '11px', fontWeight: 600 }}>{sessions.length}</span>
              <NewChatButton compact onError={setLoadError} />
            </div>
          </div>

          <div
            style={{
              flex: 1,
              minHeight: 0,
              overflowY: 'auto',
              padding: '0 8px 8px',
              display: 'flex',
              flexDirection: 'column',
              gap: '4px',
            }}
          >
            {loadError ? (
              <div
                style={{
                  margin: '8px 6px 12px',
                  borderRadius: '12px',
                  border: '1px solid rgba(248,113,113,0.24)',
                  background: 'rgba(248,113,113,0.08)',
                  color: 'var(--error)',
                  fontSize: '12px',
                  lineHeight: 1.55,
                  padding: '10px 12px',
                }}
              >
                {loadError}
              </div>
            ) : sessions.length === 0 ? (
              <p
                style={{
                  color: 'var(--text-muted)',
                  fontSize: '13px',
                  padding: '20px 10px 18px',
                  textAlign: 'center',
                  lineHeight: 1.7,
                }}
              >
                暂无对话
                <br />
                点击上方按钮开始
              </p>
            ) : (
              sessions.map(session => (
                <SessionItem key={session.id} session={session} isActive={session.id === activeSessionId} />
              ))
            )}
          </div>
        </section>

        <ThemeToggle />
      </div>
    </aside>
  )
}
