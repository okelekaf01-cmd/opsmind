'use client'

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { Database, Link2, Link2Off, RefreshCw } from 'lucide-react'
import {
  attachDataSpaceToSession,
  getDBConnection,
  listDataSpaces,
} from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { DataSpaceInfo } from '@/types'

/**
 * 会话级「绑定数据空间」入口（任务方案 v3 T4.5）。
 *
 * 与 SidebarDBConnection 并列：
 *   - SidebarDBConnection：手动配置任意数据库连接
 *   - SidebarDataspaceAttach：从已构建 KB 的 DataSpace 一键挂载
 *
 * 点击后调 POST /sessions/{id}/attach-dataspace（原子化激活 NL2SQL + KB）。
 */
export function SidebarDataspaceAttach() {
  const { state } = useAppContext()
  const sessionId = state.activeSessionId

  const [spaces, setSpaces] = useState<DataSpaceInfo[]>([])
  const [loading, setLoading] = useState(false)
  const [boundId, setBoundId] = useState<string | null>(null)
  const [boundName, setBoundName] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<string>('')

  const refreshSpaces = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const r = await listDataSpaces()
      setSpaces(r.dataspaces)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载数据空间失败')
    } finally {
      setLoading(false)
    }
  }, [])

  const refreshBinding = useCallback(async (sid: string) => {
    try {
      const info = await getDBConnection(sid)
      // 后端 DBConnectionInfo 不含 dataspace_id；这里只能粗略判断"是否 duckdb 文件
      // 指向 data/dataspaces 目录"。精准判断留给周期 3 — 当前足够日常使用。
      if (info.connected && info.dialect === 'duckdb' && info.file) {
        const file = info.file.replace(/\\/g, '/')
        const matched = spaces.find(s => s.db_path.replace(/\\/g, '/') === file)
        if (matched) {
          setBoundId(matched.id)
          setBoundName(matched.name)
          setSelected(matched.id)
          return
        }
        // 路径匹配不到（可能 spaces 还没加载完）：先标记 connected
        setBoundId('?')
        setBoundName(info.display_name || '已绑定 DuckDB')
        return
      }
      setBoundId(null)
      setBoundName(null)
    } catch {
      setBoundId(null)
      setBoundName(null)
    }
  }, [spaces])

  useEffect(() => { void refreshSpaces() }, [refreshSpaces])
  useEffect(() => {
    if (!sessionId) return
    void refreshBinding(sessionId)
  }, [sessionId, spaces, refreshBinding])

  const handleAttach = async () => {
    if (!sessionId || !selected) return
    setBusy(true)
    setError(null)
    try {
      const r = await attachDataSpaceToSession(sessionId, selected)
      setBoundId(r.dataspace_id || null)
      const sp = spaces.find(s => s.id === r.dataspace_id)
      setBoundName(sp?.name || '已绑定')
      // F9: 挂载成功后通知 StatusBar 立即刷新，不等下次轮询
      window.dispatchEvent(new CustomEvent('dataspace-attached'))
    } catch (err) {
      setError(err instanceof Error ? err.message : '挂载失败')
    } finally {
      setBusy(false)
    }
  }

  const handleDetach = async () => {
    if (!sessionId) return
    setBusy(true)
    setError(null)
    try {
      await attachDataSpaceToSession(sessionId, null)
      setBoundId(null)
      setBoundName(null)
      setSelected('')
    } catch (err) {
      setError(err instanceof Error ? err.message : '解绑失败')
    } finally {
      setBusy(false)
    }
  }

  if (!sessionId) return null

  return (
    <div
      style={{
        margin: '0 8px',
        borderRadius: '14px',
        border: '1px solid var(--layer-border)',
        background: 'rgba(255,255,255,0.02)',
        padding: '12px',
        display: 'grid',
        gap: '10px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <Database size={14} style={{ color: 'var(--brand)' }} />
        <span style={{ color: 'var(--text-bright)', fontSize: '13px', fontWeight: 700 }}>
          数据空间
        </span>
        <button
          onClick={refreshSpaces}
          title="刷新列表"
          disabled={loading}
          style={iconBtnStyle}
        >
          <RefreshCw size={11} />
        </button>
      </div>

      {boundId ? (
        <>
          <div style={{
            padding: '8px 10px',
            borderRadius: '10px',
            background: 'color-mix(in srgb, var(--brand) 12%, transparent)',
            color: 'var(--text-bright)',
            fontSize: '12px',
          }}>
            <span style={{ color: 'var(--text-muted)' }}>已绑定：</span>
            <span style={{ fontWeight: 600 }}>{boundName}</span>
          </div>
          <button
            onClick={handleDetach}
            disabled={busy}
            style={ghostBtnStyle}
          >
            <Link2Off size={12} style={{ marginRight: 6 }} />
            {busy ? '处理中…' : '解绑'}
          </button>
        </>
      ) : (
        <>
          {spaces.length === 0 ? (
            <div style={{ color: 'var(--text-muted)', fontSize: '12px', lineHeight: 1.6 }}>
              暂无可用数据空间。
              <Link href="/dataspaces" style={{ color: 'var(--brand)', marginLeft: 6 }}>
                去创建 →
              </Link>
            </div>
          ) : (
            <>
              <select
                value={selected}
                onChange={e => setSelected(e.target.value)}
                style={selectStyle}
                disabled={busy}
              >
                <option value="">选择一个数据空间…</option>
                {spaces.map(s => (
                  <option key={s.id} value={s.id}>
                    {s.name}{s.last_task_status === 'done' ? '（已就绪）' : `（${s.last_task_status || '未导入'}）`}
                  </option>
                ))}
              </select>
              <button
                onClick={handleAttach}
                disabled={busy || !selected}
                style={primaryBtnStyle}
              >
                <Link2 size={12} style={{ marginRight: 6 }} />
                {busy ? '挂载中…' : '挂载到本会话'}
              </button>
            </>
          )}
        </>
      )}

      {error && (
        <div style={{ color: '#f85149', fontSize: '11px' }}>错误：{error}</div>
      )}
    </div>
  )
}

const selectStyle: React.CSSProperties = {
  width: '100%',
  borderRadius: '10px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text)',
  padding: '8px 10px',
  fontSize: '12px',
}

const primaryBtnStyle: React.CSSProperties = {
  border: 'none',
  borderRadius: '10px',
  background: 'var(--brand)',
  color: 'white',
  padding: '8px 12px',
  fontSize: '12px',
  fontWeight: 700,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
}

const ghostBtnStyle: React.CSSProperties = {
  border: '1px solid var(--layer-border)',
  background: 'transparent',
  color: 'var(--text)',
  padding: '6px 10px',
  borderRadius: '10px',
  cursor: 'pointer',
  fontSize: '12px',
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
}

const iconBtnStyle: React.CSSProperties = {
  marginLeft: 'auto',
  border: '1px solid var(--layer-border)',
  background: 'transparent',
  color: 'var(--text-muted)',
  padding: '4px 6px',
  borderRadius: '8px',
  cursor: 'pointer',
}
