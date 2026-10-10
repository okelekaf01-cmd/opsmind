'use client'

import { useEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ChevronDown, Database, ExternalLink, FolderKanban, Plus } from 'lucide-react'
import { createDataProjectSession, getDataProjectConnection, getSessionDataProject, listDataProjects } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { DataProjectInfo, DBConnectionInfo } from '@/types'

export function ProjectContextBar() {
  const router = useRouter()
  const { state } = useAppContext()
  const [project, setProject] = useState<DataProjectInfo | null>(null)
  const [projects, setProjects] = useState<DataProjectInfo[]>([])
  const [connection, setConnection] = useState<DBConnectionInfo | null>(null)
  const [open, setOpen] = useState(false)
  const [switching, setSwitching] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const sessionId = state.activeSessionId
    if (!sessionId) { setProject(null); setConnection(null); return }
    let cancelled = false
    void getSessionDataProject(sessionId).then(async value => {
      if (cancelled) return
      setProject(value)
      if (!value?.source_kind) { setConnection(null); return }
      try { const source = await getDataProjectConnection(value.project_id); if (!cancelled) setConnection(source) }
      catch { if (!cancelled) setConnection(null) }
    }).catch(() => { if (!cancelled) { setProject(null); setConnection(null) } })
    return () => { cancelled = true }
  }, [state.activeSessionId])

  useEffect(() => {
    if (!open) return
    void listDataProjects().then(setProjects).catch(() => setProjects([]))
    const close = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    window.addEventListener('mousedown', close)
    return () => window.removeEventListener('mousedown', close)
  }, [open])

  const switchProject = async (target: DataProjectInfo) => {
    if (target.project_id === project?.project_id) { setOpen(false); return }
    setSwitching(target.project_id)
    try {
      const created = await createDataProjectSession(target.project_id)
      setOpen(false)
      router.push(`/chat?session=${encodeURIComponent(created.session_id)}`)
    } finally {
      setSwitching(null)
    }
  }

  const source = project?.source_kind === 'dataspace' ? 'DataSpace' : connection?.dialect?.toUpperCase() ?? '数据库'
  const location = connection?.host ? ` · ${connection.host}${connection.port ? `:${connection.port}` : ''}` : ''

  return <div ref={rootRef} style={{ position: 'relative', borderBottom: '1px solid var(--layer-border)' }}>
    <button onClick={() => setOpen(value => !value)} style={{ padding: '10px 28px', border: 'none', background: 'transparent', width: '100%', display: 'flex', alignItems: 'center', gap: '10px', textAlign: 'left', cursor: 'pointer' }}>
      <span style={{ display: 'grid', placeItems: 'center', width: '27px', height: '27px', borderRadius: '8px', background: 'var(--brand-light)', color: 'var(--brand)' }}><FolderKanban size={14} /></span>
      <span style={{ minWidth: 0, flex: 1 }}>
        <strong style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: '13px', color: 'var(--text-bright)' }}>{project?.name ?? '选择数据项目'}</strong>
        <small style={{ color: 'var(--text-muted)', fontSize: '11px' }}>{project ? `${source}${location} · ${connection?.table_count ?? project.table_count ?? 0} 张表 · 只读` : '旧会话 / 临时会话，当前没有项目上下文'}</small>
      </span>
      <ChevronDown size={14} color="var(--text-muted)" />
    </button>
    {open && <div style={{ position: 'absolute', zIndex: 60, top: 'calc(100% + 8px)', left: '28px', width: 'min(390px, calc(100vw - 56px))', border: '1px solid var(--layer-border)', borderRadius: '16px', background: 'var(--surface)', boxShadow: '0 18px 50px rgba(0,0,0,.22)', padding: '8px' }}>
      <div style={{ padding: '8px 10px 6px', color: 'var(--text-muted)', fontSize: '10px', fontWeight: 800, letterSpacing: '.12em', textTransform: 'uppercase' }}>切换数据项目</div>
      {projects.length === 0 ? <div style={{ padding: '18px 10px', color: 'var(--text-muted)', fontSize: '12px' }}>还没有数据项目</div> : projects.map(item => <button key={item.project_id} disabled={switching !== null} onClick={() => void switchProject(item)} style={{ width: '100%', display: 'flex', alignItems: 'center', gap: '10px', border: 'none', borderRadius: '11px', background: item.project_id === project?.project_id ? 'var(--brand-light)' : 'transparent', padding: '10px', textAlign: 'left', cursor: 'pointer', opacity: switching && switching !== item.project_id ? .45 : 1 }}><Database size={14} color={item.project_id === project?.project_id ? 'var(--brand)' : 'var(--text-muted)'} /><span style={{ minWidth: 0, flex: 1 }}><strong style={{ display: 'block', color: 'var(--text-bright)', fontSize: '12px' }}>{item.name}</strong><small style={{ color: 'var(--text-muted)', fontSize: '10px' }}>{item.source_kind === 'dataspace' ? 'DataSpace' : item.source_kind === 'database' ? '外部数据库' : '尚未配置数据源'} · {item.table_count ?? 0} 张表</small></span>{switching === item.project_id && <small style={{ color: 'var(--brand)' }}>切换中…</small>}</button>)}
      <div style={{ display: 'flex', gap: '6px', borderTop: '1px solid var(--layer-border)', marginTop: '7px', paddingTop: '7px' }}>
        <button onClick={() => router.push('/database')} style={{ flex: 1, display: 'inline-flex', justifyContent: 'center', alignItems: 'center', gap: '6px', border: 'none', borderRadius: '10px', background: 'var(--brand)', color: '#fff', padding: '9px', fontSize: '11px', fontWeight: 700, cursor: 'pointer' }}><Plus size={12} />新建或选择项目</button>
        {project && <button onClick={() => router.push(`/database/${encodeURIComponent(project.project_id)}`)} style={{ display: 'inline-flex', alignItems: 'center', gap: '5px', border: '1px solid var(--border)', borderRadius: '10px', background: 'transparent', color: 'var(--text)', padding: '9px 11px', fontSize: '11px', fontWeight: 700, cursor: 'pointer' }}>查看项目 <ExternalLink size={11} /></button>}
      </div>
    </div>}
  </div>
}
