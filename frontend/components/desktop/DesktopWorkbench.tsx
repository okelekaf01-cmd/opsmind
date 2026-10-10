'use client'

import { useEffect, useState, type ReactNode } from 'react'
import { Activity, ChevronLeft, ChevronRight, CircleAlert, FolderOpen, PanelRightClose, PanelRightOpen, RefreshCw } from 'lucide-react'
import { AgentTraceCard } from '@/components/chat/AgentTraceCard'
import { getDesktopBridge, type DesktopHostDetail, type DesktopHostStatus } from '@/lib/desktopBridge'
import { getDBConnection } from '@/lib/api'
import type { AgentTraceEntry, DBConnectionInfo, FileInfo, Session } from '@/types'

interface DesktopWorkbenchProps {
  children: ReactNode
  session: Session | null
  file: FileInfo | null
  traces: AgentTraceEntry[]
  isTaskRunning: boolean
}

function hostStatusLabel(status: DesktopHostStatus | null): string {
  const value = status?.phase
  if (value === 'ready') return '服务已就绪'
  if (value === 'failed') return '服务启动失败'
  if (value === 'starting') return '服务启动中'
  return status?.message ?? '正在连接桌面宿主'
}

function diagnosticTitle(detail: DesktopHostDetail | null | undefined, fallback?: string): string | undefined {
  if (!detail) return fallback
  if (typeof detail.error === 'string') return detail.error
  if (Array.isArray(detail.recentOutput)) {
    for (let index = detail.recentOutput.length - 1; index >= 0; index -= 1) {
      const latest = detail.recentOutput[index]
      if (typeof latest === 'string' && latest.trim()) return latest.trim()
    }
  }
  return fallback
}

export function DesktopWorkbench({ children, session, file, traces, isTaskRunning }: DesktopWorkbenchProps) {
  const [bridge, setBridge] = useState<ReturnType<typeof getDesktopBridge>>(null)
  const [hostStatus, setHostStatus] = useState<DesktopHostStatus | null>(null)
  const [connection, setConnection] = useState<{ sessionId: string; info: DBConnectionInfo } | null>(null)
  const [traceOpen, setTraceOpen] = useState(true)

  useEffect(() => {
    const nextBridge = getDesktopBridge()
    setBridge(nextBridge)
    if (!nextBridge) return

    let active = true
    Promise.resolve(nextBridge.getStatus())
      .then(status => { if (active) setHostStatus(status) })
      .catch(() => { if (active) setHostStatus({ phase: 'failed', message: '无法读取桌面服务状态' }) })
    const unsubscribe = nextBridge.onStatus(status => setHostStatus(status))
    return () => {
      active = false
      unsubscribe?.()
    }
  }, [])

  useEffect(() => {
    const desktopBridge = getDesktopBridge()
    setConnection(null)
    if (!desktopBridge || !session) {
      return
    }
    let active = true
    const refresh = () => {
      void getDBConnection(session.id)
        .then(info => { if (active) setConnection({ sessionId: session.id, info }) })
        .catch(() => { if (active) setConnection(null) })
    }
    refresh()
    window.addEventListener('dataspace-attached', refresh)
    return () => {
      active = false
      window.removeEventListener('dataspace-attached', refresh)
    }
  }, [session?.id])

  if (!bridge) return <>{children}</>

  const activeConnection = connection && connection.sessionId === session?.id ? connection.info : null
  const sourceLabel = file
    ? `${file.name} · ${file.rows.toLocaleString()} 行 × ${file.columns} 列`
    : activeConnection?.connected
      ? activeConnection.display_name ?? activeConnection.database ?? activeConnection.file ?? `${activeConnection.dialect ?? '数据库'} 数据源`
    : session?.has_file
      ? '正在读取当前会话的数据源'
      : '未附加数据源'
  const hostFailed = hostStatus?.phase === 'failed'

  return (
    <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
      <header style={{ padding: '13px 24px', borderBottom: '1px solid var(--layer-border)', background: 'var(--bg)', display: 'flex', alignItems: 'center', gap: '16px', flexShrink: 0 }}>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div style={{ color: 'var(--text-bright)', fontSize: '14px', fontWeight: 700, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {session?.name ?? '选择或新建任务'}
          </div>
          <div title="Ctrl+Shift+N 新建任务 · Ctrl+L 聚焦输入" style={{ marginTop: '3px', color: 'var(--text-muted)', fontSize: '12px', display: 'flex', alignItems: 'center', gap: '6px', overflow: 'hidden' }}>
            <FolderOpen size={13} />
            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{sourceLabel}</span>
          </div>
        </div>
        <div title={hostFailed ? diagnosticTitle(hostStatus?.detail, hostStatus?.message) : hostStatus?.message} style={{ display: 'flex', alignItems: 'center', gap: '8px', color: hostFailed ? 'var(--error)' : 'var(--text-muted)', fontSize: '12px', whiteSpace: 'nowrap' }}>
          {hostFailed ? <CircleAlert size={14} /> : <Activity size={14} />}
          <span>{hostStatusLabel(hostStatus)}</span>
          {hostFailed && (
            <button onClick={() => void bridge.retry()} title="重试启动服务" style={iconButtonStyle}>
              <RefreshCw size={14} />
            </button>
          )}
          <button onClick={() => setTraceOpen(value => !value)} title={traceOpen ? '收起调查面板' : '展开调查面板'} style={iconButtonStyle}>
            {traceOpen ? <PanelRightClose size={15} /> : <PanelRightOpen size={15} />}
          </button>
        </div>
      </header>
      <div style={{ flex: 1, minHeight: 0, display: 'flex', overflow: 'hidden' }}>
        <div style={{ flex: 1, minWidth: 0, minHeight: 0, display: 'flex', overflow: 'hidden' }}>{children}</div>
        {traceOpen && (
          <aside style={{ width: '320px', flexShrink: 0, borderLeft: '1px solid var(--layer-border)', background: 'var(--surface)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
            <div style={{ padding: '16px 16px 12px', borderBottom: '1px solid var(--layer-border)', display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Activity size={15} color="var(--brand)" />
              <div style={{ flex: 1 }}>
                <div style={{ color: 'var(--text-bright)', fontSize: '13px', fontWeight: 700 }}>调查过程</div>
                <div style={{ color: 'var(--text-muted)', fontSize: '11px', marginTop: '2px' }}>仅显示本次会话收到的执行轨迹</div>
              </div>
              <button onClick={() => setTraceOpen(false)} title="收起调查面板" style={iconButtonStyle}><ChevronRight size={15} /></button>
            </div>
            <div style={{ minHeight: 0, overflowY: 'auto', padding: '12px' }}>
              {traces.length > 0 ? <AgentTraceCard traces={traces} streamDone={!isTaskRunning} /> : (
                <div style={{ padding: '16px 8px', color: 'var(--text-muted)', fontSize: '12px', lineHeight: 1.7 }}>
                  当前没有可显示的调查轨迹。发起数据调查后，这里会展示后端实际返回的阶段和失败信息。
                </div>
              )}
            </div>
          </aside>
        )}
        {!traceOpen && <button onClick={() => setTraceOpen(true)} title="展开调查面板" style={{ ...iconButtonStyle, alignSelf: 'flex-start', margin: '12px 10px' }}><ChevronLeft size={15} /></button>}
      </div>
    </div>
  )
}

const iconButtonStyle = {
  width: '30px',
  height: '30px',
  borderRadius: '8px',
  border: '1px solid var(--layer-border)',
  background: 'transparent',
  color: 'var(--text-muted)',
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
} as const
