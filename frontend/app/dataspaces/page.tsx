'use client'

import Link from 'next/link'
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import {
  Database,
  FolderPlus,
  HardDriveDownload,
  ListChecks,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import {
  createDataSpace,
  deleteDataSpace,
  listDataSpaces,
} from '@/lib/api'
import type { DataSpaceInfo } from '@/types'

function formatTime(iso?: string | null): string {
  if (!iso) return '-'
  try {
    const d = new Date(iso)
    return d.toLocaleString('zh-CN', { hour12: false })
  } catch {
    return iso
  }
}

function statusBadge(status?: string | null): { label: string; bg: string; fg: string } {
  switch (status) {
    case 'done':
      return { label: '就绪', bg: 'rgba(46,160,67,0.18)', fg: '#3fb950' }
    case 'pending':
    case 'ingesting':
    case 'building_kb':
      return { label: '处理中', bg: 'rgba(187,128,9,0.18)', fg: '#f0b441' }
    case 'ingest_failed':
    case 'build_kb_failed':
    case 'cleanup_failed':
      return { label: '失败', bg: 'rgba(218,54,51,0.18)', fg: '#f85149' }
    default:
      return { label: '未导入', bg: 'rgba(255,255,255,0.05)', fg: 'var(--text-muted)' }
  }
}

export default function DataSpacesListPage() {
  const [spaces, setSpaces] = useState<DataSpaceInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [creating, setCreating] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  // F3: 创建成功 toast
  const [successToast, setSuccessToast] = useState<{ id: string; name: string } | null>(null)
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const refresh = async () => {
    setLoading(true)
    setError(null)
    try {
      const r = await listDataSpaces()
      setSpaces(r.dataspaces)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { void refresh() }, [])

  const handleCreate = async () => {
    if (!name.trim()) return
    setCreating(true)
    setError(null)
    try {
      const created = await createDataSpace(name.trim(), description.trim() || undefined)
      // F3: 显示带 CTA 的 toast，5 秒后自动消失
      if (toastTimer.current) clearTimeout(toastTimer.current)
      setSuccessToast({ id: created.id, name: created.name })
      toastTimer.current = setTimeout(() => setSuccessToast(null), 5000)
      setName('')
      setDescription('')
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '创建失败')
    } finally {
      setCreating(false)
    }
  }

  const handleDelete = async (space: DataSpaceInfo) => {
    if (!confirm(`确认删除「${space.name}」？将同时移除 DuckDB 数据文件，不可恢复。`)) return
    try {
      await deleteDataSpace(space.id, { dropDb: true })
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败')
    }
  }

  return (
    <AppShell>
      <div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 40px' }}>
        <div style={{ maxWidth: '1100px', margin: '0 auto', display: 'grid', gap: '22px' }}>
          <header style={{ display: 'grid', gap: '8px' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: '13px', letterSpacing: '0.12em' }}>
              DATA SPACE
            </div>
            <h1 style={{ margin: 0, color: 'var(--text-bright)', fontSize: '34px', letterSpacing: '-0.04em' }}>
              数据空间
            </h1>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px', lineHeight: 1.7 }}>
              上传 CSV 数据集后自动导入 DuckDB 并构建知识库。每个数据空间可挂载到多个会话复用。
            </p>
          </header>

          {/* 创建 */}
          <section style={cardStyle}>
            <div style={sectionHeaderStyle}>
              <div style={iconWrapStyle}><FolderPlus size={16} /></div>
              <div>
                <div style={sectionTitleStyle}>新建数据空间</div>
                <div style={sectionDescStyle}>同一用户下名字唯一；创建后到详情页上传 CSV。</div>
              </div>
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 2fr auto', gap: '12px' }}>
              <input
                value={name}
                onChange={e => setName(e.target.value)}
                placeholder="名字（≤80 字符）"
                style={fieldStyle}
                disabled={creating}
              />
              <input
                value={description}
                onChange={e => setDescription(e.target.value)}
                placeholder="描述（可选）"
                style={fieldStyle}
                disabled={creating}
              />
              <button
                onClick={handleCreate}
                disabled={creating || !name.trim()}
                style={{ ...primaryButtonStyle, display: 'inline-flex', alignItems: 'center', gap: '6px' }}
              >
                {creating && (
                  <span style={{
                    display: 'inline-block', width: '12px', height: '12px',
                    border: '2px solid rgba(255,255,255,0.3)',
                    borderTopColor: '#fff', borderRadius: '50%',
                    animation: 'spin 0.7s linear infinite',
                  }} />
                )}
                {creating ? '创建中…' : '创建'}
              </button>
            </div>
          </section>

          {/* 列表 */}
          <section style={cardStyle}>
            <div style={sectionHeaderStyle}>
              <div style={iconWrapStyle}><ListChecks size={16} /></div>
              <div style={{ flex: 1 }}>
                <div style={sectionTitleStyle}>我的数据空间</div>
                <div style={sectionDescStyle}>
                  {loading ? '加载中…' : `共 ${spaces.length} 个`}
                </div>
              </div>
              <button onClick={refresh} disabled={loading} style={ghostButtonStyle}>
                <RefreshCw size={14} style={{ marginRight: 6 }} />刷新
              </button>
            </div>

            {error && (
              <div style={{ color: '#f85149', fontSize: '13px' }}>错误：{error}</div>
            )}

            {!loading && spaces.length === 0 && (
              <div style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
                还没有数据空间，先在上方创建一个。
              </div>
            )}

            {spaces.length > 0 && (
              <div style={{ overflowX: 'auto' }}>
                <table style={tableStyle}>
                  <thead>
                    <tr>
                      <th style={thStyle}>名字</th>
                      <th style={thStyle}>描述</th>
                      <th style={thStyle}>状态</th>
                      <th style={thStyle}>最近任务</th>
                      <th style={thStyle}>创建时间</th>
                      <th style={thStyle}>操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {spaces.map(s => {
                      const badge = statusBadge(s.last_task_status)
                      return (
                        <tr key={s.id}>
                          <td style={tdStyle}>
                            <Link
                              href={`/dataspaces/${encodeURIComponent(s.id)}`}
                              style={{ color: 'var(--brand)', textDecoration: 'none', fontWeight: 600 }}
                            >
                              <Database size={14} style={{ verticalAlign: 'middle', marginRight: 6 }} />
                              {s.name}
                            </Link>
                          </td>
                          <td style={tdStyle}>{s.description || '-'}</td>
                          <td style={tdStyle}>
                            <span style={{
                              padding: '4px 10px',
                              borderRadius: '999px',
                              background: badge.bg,
                              color: badge.fg,
                              fontSize: '12px',
                              fontWeight: 600,
                            }}>
                              {badge.label}
                            </span>
                          </td>
                          <td style={tdStyle}>{formatTime(s.last_task_finished_at)}</td>
                          <td style={tdStyle}>{formatTime(s.created_at)}</td>
                          <td style={tdStyle}>
                            <Link
                              href={`/dataspaces/${encodeURIComponent(s.id)}`}
                              style={{ ...ghostButtonStyle, marginRight: 6 } as CSSProperties}
                            >
                              <HardDriveDownload size={14} style={{ marginRight: 4 }} />
                              管理
                            </Link>
                            <button
                              onClick={() => handleDelete(s)}
                              style={dangerButtonStyle}
                              title="删除（含 DuckDB 文件）"
                            >
                              <Trash2 size={14} />
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </div>
      {/* F3: 创建成功 toast */}
      {successToast && (
        <div style={{
          position: 'fixed', bottom: '28px', right: '28px', zIndex: 9999,
          background: 'var(--surface-high)', border: '1px solid var(--layer-border)',
          borderRadius: '16px', padding: '14px 18px',
          boxShadow: '0 8px 32px rgba(0,0,0,0.3)',
          display: 'flex', alignItems: 'center', gap: '14px',
          animation: 'slideUp 0.2s ease',
        }}>
          <span style={{ color: 'var(--text-bright)', fontSize: '14px' }}>
            ✓ 「{successToast.name}」已创建
          </span>
          <Link
            href={`/dataspaces/${encodeURIComponent(successToast.id)}`}
            onClick={() => setSuccessToast(null)}
            style={{
              border: 'none', borderRadius: '10px',
              background: 'var(--brand)', color: '#fff',
              padding: '6px 12px', fontSize: '13px', fontWeight: 700,
              cursor: 'pointer', textDecoration: 'none', whiteSpace: 'nowrap',
            }}
          >
            立即上传 →
          </Link>
          <button
            onClick={() => setSuccessToast(null)}
            style={{ background: 'none', border: 'none', cursor: 'pointer',
                     color: 'var(--text-muted)', fontSize: '16px', padding: 0 }}
          >✕</button>
        </div>
      )}
      <style jsx>{`
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
        @keyframes slideUp { from { transform: translateY(12px); opacity: 0; } to { transform: translateY(0); opacity: 1; } }
      `}</style>
    </AppShell>
  )
}

const cardStyle: CSSProperties = {
  borderRadius: '24px',
  border: '1px solid var(--layer-border)',
  background: 'color-mix(in srgb, var(--surface) 88%, transparent)',
  padding: '20px',
  display: 'grid',
  gap: '16px',
}

const sectionHeaderStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
}

const iconWrapStyle: CSSProperties = {
  width: '38px',
  height: '38px',
  borderRadius: '14px',
  display: 'grid',
  placeItems: 'center',
  background: 'rgba(255,255,255,0.05)',
  color: 'var(--brand)',
}

const sectionTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontWeight: 700,
  fontSize: '16px',
}

const sectionDescStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
  marginTop: '2px',
}

const fieldStyle: CSSProperties = {
  width: '100%',
  borderRadius: '14px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text)',
  padding: '12px 14px',
}

const primaryButtonStyle: CSSProperties = {
  border: 'none',
  borderRadius: '14px',
  background: 'var(--brand)',
  color: 'white',
  padding: '12px 16px',
  fontWeight: 700,
  cursor: 'pointer',
}

const ghostButtonStyle: CSSProperties = {
  border: '1px solid var(--layer-border)',
  background: 'transparent',
  color: 'var(--text)',
  padding: '8px 12px',
  borderRadius: '12px',
  cursor: 'pointer',
  fontSize: '13px',
  display: 'inline-flex',
  alignItems: 'center',
}

const dangerButtonStyle: CSSProperties = {
  border: '1px solid rgba(218,54,51,0.4)',
  background: 'rgba(218,54,51,0.08)',
  color: '#f85149',
  padding: '8px 10px',
  borderRadius: '12px',
  cursor: 'pointer',
  fontSize: '13px',
}

const tableStyle: CSSProperties = {
  width: '100%',
  borderCollapse: 'collapse',
  fontSize: '13px',
}

const thStyle: CSSProperties = {
  textAlign: 'left',
  padding: '10px 12px',
  borderBottom: '1px solid var(--layer-border)',
  color: 'var(--text-muted)',
  fontSize: '12px',
  letterSpacing: '0.05em',
  fontWeight: 600,
}

const tdStyle: CSSProperties = {
  padding: '12px',
  borderBottom: '1px solid color-mix(in srgb, var(--layer-border) 50%, transparent)',
  color: 'var(--text)',
}
