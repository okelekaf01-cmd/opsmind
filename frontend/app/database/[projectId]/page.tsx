'use client'

import { FormEvent, useEffect, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'
import { ArrowLeft, ArrowRight, Database, Link2, LoaderCircle, MessageSquare, Play, Save } from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import { DatabaseExplorer } from '@/components/database/DatabaseExplorer'
import { AnalyticsWorkspace } from '@/components/database/AnalyticsWorkspace'
import { AnalystWorkspace } from '@/components/database/AnalystWorkspace'
import { ProjectCollaboration } from '@/components/chat/ProjectCollaboration'
import { DashboardWorkspace } from '@/components/database/DashboardWorkspace'
import { bindDataProjectDataSpace, createDataProjectSession, getDataProject, listDataProjectSessions, listDataSpaces, saveDataProjectConnection } from '@/lib/api'
import type { DataProjectInfo, DataSpaceInfo, DBConnectionConfig, Session } from '@/types'

const DIALECTS = ['mysql', 'postgresql', 'sqlite', 'duckdb'] as const

export const dynamic = 'force-dynamic'

export default function DataProjectDetailPage() {
  const params = useParams<{ projectId: string }>()
  const router = useRouter()
  const projectId = Array.isArray(params.projectId) ? params.projectId[0] : params.projectId
  const [project, setProject] = useState<DataProjectInfo | null>(null)
  const [spaces, setSpaces] = useState<DataSpaceInfo[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [workspaceDirty, setWorkspaceDirty] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tab, setTab] = useState<'collaboration' | 'overview' | 'analytics' | 'workspace' | 'dashboards' | 'source' | 'schema' | 'sessions'>('collaboration')
  const [dataspaceId, setDataspaceId] = useState('')
  const [config, setConfig] = useState<DBConnectionConfig>({ dialect: 'mysql', host: '127.0.0.1', port: 3306, database: '', user: '', password: '' })
  const canLeaveWorkspace = () => !workspaceDirty || window.confirm('查询或图表有未保存修改，仍要离开？')

  const load = async () => {
    if (!projectId) return
    setLoading(true); setError(null)
    try {
      const [nextProject, dataSpaces, projectSessions] = await Promise.all([getDataProject(projectId), listDataSpaces(), listDataProjectSessions(projectId)])
      setProject(nextProject); setSpaces(dataSpaces.dataspaces); setSessions(projectSessions); setDataspaceId(nextProject.dataspace_id ?? '')
    } catch (problem) { setError(problem instanceof Error ? problem.message : '加载数据项目失败') }
    finally { setLoading(false) }
  }
  useEffect(() => { void load() }, [projectId])

  const saveDatabase = async (event: FormEvent) => {
    event.preventDefault(); if (!projectId) return
    setSaving(true); setError(null)
    try { await saveDataProjectConnection(projectId, config); await load(); setTab('overview') }
    catch (problem) { setError(problem instanceof Error ? problem.message : '数据库连接保存失败') }
    finally { setSaving(false) }
  }
  const bindSpace = async () => {
    if (!projectId || !dataspaceId) return
    setSaving(true); setError(null)
    try { await bindDataProjectDataSpace(projectId, dataspaceId); await load(); setTab('overview') }
    catch (problem) { setError(problem instanceof Error ? problem.message : '绑定数据空间失败') }
    finally { setSaving(false) }
  }
  const begin = async () => {
    if (workspaceDirty && !window.confirm('查询或图表有未保存修改，仍要开始调查？')) return
    if (!projectId) return
    setSaving(true); setError(null)
    try { const session = await createDataProjectSession(projectId); router.push(`/chat?session=${encodeURIComponent(session.session_id)}`) }
    catch (problem) { setError(problem instanceof Error ? problem.message : '创建项目会话失败') }
    finally { setSaving(false) }
  }

  if (loading) return <AppShell><div className="grid flex-1 place-items-center text-sm text-[var(--text-muted)]"><span className="flex items-center gap-2"><LoaderCircle size={17} className="animate-spin" />正在加载数据项目…</span></div></AppShell>
  if (!project) return <AppShell><div className="grid flex-1 place-items-center p-6"><div className="text-center"><p className="text-sm text-[var(--error)]">{error ?? '数据项目不存在或无权访问'}</p><button onClick={() => { if (canLeaveWorkspace()) router.push('/database') }} className="mt-4 text-sm font-bold text-[var(--brand)]">返回数据项目</button></div></div></AppShell>

  const sourceLabel = project.source_kind === 'dataspace' ? 'DataSpace' : project.source_kind === 'database' ? project.connection?.dialect?.toUpperCase() ?? '外部数据库' : '尚未配置'
  return <AppShell><div className="min-h-0 flex-1 overflow-y-auto bg-[var(--bg)]">
    <header className="border-b border-[var(--layer-border)] px-5 py-5 lg:px-8"><div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4"><button onClick={() => { if (canLeaveWorkspace()) router.push('/database') }} className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--text-muted)]"><ArrowLeft size={14} />数据项目</button><div className="min-w-0 flex-1"><h1 className="truncate text-xl font-bold text-[var(--text-bright)]">{project.name}</h1><p className="mt-1 text-xs text-[var(--text-muted)]">{project.description || '管理数据源、表结构和项目会话'}</p></div><button disabled={saving || !project.source_kind} onClick={() => void begin()} className="inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50"><Play size={14} />开始调查</button></div></header>
    <div className="mx-auto max-w-6xl px-5 py-6 lg:px-8">{error && <div className="mb-5 rounded-xl border border-[rgba(248,113,113,0.3)] bg-[rgba(248,113,113,0.08)] px-4 py-3 text-sm text-[var(--error)]">{error}</div>}
      <nav className="mb-6 flex flex-wrap items-center gap-3 border-b border-[var(--layer-border)] pb-3"><button onClick={() => { if (canLeaveWorkspace()) setTab('collaboration') }} className="min-h-11 rounded-lg px-3 py-2 text-sm font-semibold text-[var(--brand)]">协作分析</button><details className="relative"><summary className="cursor-pointer rounded-lg border border-[var(--border)] px-3 py-3 text-xs text-[var(--text-muted)]">数据与工具</summary><div className="absolute left-0 z-20 mt-2 grid w-44 gap-1 rounded-xl border border-[var(--border)] bg-[var(--surface)] p-2 shadow-lg">{([['workspace', '查询与图表'], ['dashboards', '协作看板'], ['analytics', '指标与看板'], ['overview', '数据概览'], ['source', '数据源'], ['schema', '表与关系'], ['sessions', '历史会话']] as const).map(([key,label]) => <button key={key} onClick={event => { if (key === tab || canLeaveWorkspace()) { setTab(key); event.currentTarget.closest('details')?.removeAttribute('open') } }} className="min-h-11 rounded-lg px-3 py-2 text-left text-xs text-[var(--text-muted)]">{label}</button>)}</div></details></nav>
      {tab === 'collaboration' && (project.source_kind ? <ProjectCollaboration key={projectId} projectId={projectId} source={sourceLabel} sessions={sessions} onDirtyChange={setWorkspaceDirty} onProfessional={() => { if (canLeaveWorkspace()) setTab('workspace') }} /> : <section className="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-6"><h2>先接入数据，再开始协作分析</h2><button className="mt-4 text-sm text-[var(--brand)]" onClick={() => setTab('source')}>配置数据源</button></section>)}
      {tab === 'workspace' && (project.source_kind ? <AnalystWorkspace key={projectId} projectId={projectId} onDirtyChange={setWorkspaceDirty} /> : <section className="rounded-xl border border-[var(--layer-border)] bg-[var(--surface)] p-6"><h2 className="text-sm font-bold">先配置主数据源</h2><p className="my-3 text-xs text-[var(--text-muted)]">连接数据库或数据空间后，可与 AI 一起编辑查询和图表。</p><button onClick={() => setTab('source')} className="text-xs font-bold text-[var(--brand)]">配置数据源</button></section>)}
      {tab === 'dashboards' && <DashboardWorkspace key={projectId} projectId={projectId} onDirtyChange={setWorkspaceDirty} />}
      {tab === 'analytics' && (project.source_kind ? <AnalyticsWorkspace key={projectId} projectId={projectId} /> : <section className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-6"><h2 className="text-sm font-bold text-[var(--text-bright)]">先配置主数据源</h2><p className="my-3 text-xs text-[var(--text-muted)]">连接订单与退款数据后，即可定义指标口径并保存看板。</p><button className="text-xs font-bold text-[var(--brand)]" onClick={() => setTab('source')}>配置数据源 →</button></section>)}
      {tab === 'overview' && <div className="grid gap-5 lg:grid-cols-[1.5fr_1fr]"><section className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5"><div className="flex items-center gap-2 text-sm font-bold text-[var(--text-bright)]"><Database size={16} className="text-[var(--brand)]" />主数据源</div><div className="mt-4 rounded-xl bg-[var(--card-bg)] p-4"><div className="text-base font-bold text-[var(--text-bright)]">{sourceLabel}</div><p className="mt-1 text-xs text-[var(--text-muted)]">{project.source_kind === 'dataspace' ? '该项目引用 DataSpace，不复制其 DuckDB 数据文件。' : project.source_kind === 'database' ? '数据库连接仅保存于项目；所有查询均通过只读安全链。' : '请选择外部数据库或已经构建完成的数据空间。'}</p></div><button onClick={() => setTab('source')} className="mt-4 inline-flex items-center gap-2 text-xs font-bold text-[var(--brand)]">配置数据源 <ArrowRight size={13} /></button></section><section className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5"><div className="text-xs font-bold uppercase tracking-widest text-[var(--text-muted)]">Project context</div><div className="mt-4 grid grid-cols-2 gap-3"><Metric label="数据表" value={String(project.table_count ?? 0)} /><Metric label="历史会话" value={String(project.session_count ?? 0)} /></div></section></div>}
      {tab === 'source' && <div className="grid gap-5 lg:grid-cols-2"><form onSubmit={saveDatabase} className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5"><h2 className="flex items-center gap-2 text-sm font-bold text-[var(--text-bright)]"><Database size={16} className="text-[var(--brand)]" />连接外部数据库</h2><div className="mt-4 grid gap-3"><select value={config.dialect} onChange={event => setConfig(current => ({ ...current, dialect: event.target.value as DBConnectionConfig['dialect'] }))} className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]">{DIALECTS.map(dialect => <option key={dialect} value={dialect}>{dialect.toUpperCase()}</option>)}</select>{config.dialect === 'sqlite' || config.dialect === 'duckdb' ? <input value={config.file ?? ''} onChange={event => setConfig(current => ({ ...current, file: event.target.value }))} placeholder="数据库文件路径" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /> : <><div className="grid grid-cols-[1fr_110px] gap-3"><input value={config.host ?? ''} onChange={event => setConfig(current => ({ ...current, host: event.target.value }))} placeholder="主机" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /><input value={config.port ?? ''} onChange={event => setConfig(current => ({ ...current, port: Number(event.target.value) || undefined }))} placeholder="端口" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /></div><input value={config.database ?? ''} onChange={event => setConfig(current => ({ ...current, database: event.target.value }))} placeholder="数据库名" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /><div className="grid grid-cols-2 gap-3"><input value={config.user ?? ''} onChange={event => setConfig(current => ({ ...current, user: event.target.value }))} placeholder="用户名" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /><input type="password" value={config.password ?? ''} onChange={event => setConfig(current => ({ ...current, password: event.target.value }))} placeholder="密码" className="rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]" /></div></>}<button disabled={saving} className="inline-flex w-fit items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50"><Save size={14} />{saving ? '正在验证并保存…' : '验证并保存连接'}</button></div></form><section className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5"><h2 className="flex items-center gap-2 text-sm font-bold text-[var(--text-bright)]"><Link2 size={16} className="text-[var(--brand)]" />绑定 DataSpace</h2><p className="mt-3 text-xs leading-5 text-[var(--text-muted)]">绑定后项目直接引用该数据空间。更换来源不会删除原始数据库或数据空间。</p><select value={dataspaceId} onChange={event => setDataspaceId(event.target.value)} className="mt-4 w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)]"><option value="">选择已构建的数据空间</option>{spaces.filter(space => space.last_task_status === 'done').map(space => <option key={space.id} value={space.id}>{space.name}</option>)}</select><button disabled={saving || !dataspaceId} onClick={() => void bindSpace()} className="mt-3 inline-flex items-center gap-2 rounded-xl border border-[var(--brand)] px-4 py-2.5 text-xs font-bold text-[var(--brand)] disabled:opacity-50"><Link2 size={14} />绑定到本项目</button></section></div>}
      {tab === 'schema' && <div className="-mx-5 -mb-6 min-h-[620px] lg:-mx-8"><DatabaseExplorer projectId={projectId} /></div>}
      {tab === 'sessions' && <section className="rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5"><div className="flex items-center justify-between gap-4"><div><h2 className="flex items-center gap-2 text-sm font-bold text-[var(--text-bright)]"><MessageSquare size={16} className="text-[var(--brand)]" />项目会话</h2><p className="mt-1 text-xs text-[var(--text-muted)]">每个会话共享当前项目的数据源与只读权限边界。</p></div><button disabled={saving || !project.source_kind} onClick={() => void begin()} className="inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50"><Play size={14} />新建调查</button></div><div className="mt-5 grid gap-2">{sessions.length === 0 ? <div className="rounded-xl bg-[var(--card-bg)] px-4 py-8 text-center text-sm text-[var(--text-muted)]">这个项目还没有调查会话。</div> : sessions.map(session => <button key={session.id} onClick={() => router.push(`/chat?session=${encodeURIComponent(session.id)}`)} className="flex items-center gap-3 rounded-xl border border-[var(--layer-border)] bg-[var(--card-bg)] px-4 py-3 text-left transition hover:border-[var(--brand)]"><MessageSquare size={15} className="shrink-0 text-[var(--brand)]" /><span className="min-w-0 flex-1 truncate text-sm font-semibold text-[var(--text-bright)]">{session.name}</span><span className="shrink-0 text-[11px] text-[var(--text-muted)]">{new Date(session.created_at).toLocaleString('zh-CN')}</span><ArrowRight size={14} className="shrink-0 text-[var(--text-muted)]" /></button>)}</div></section>}
    </div>
  </div></AppShell>
}

function Metric({ label, value }: { label: string; value: string }) { return <div className="rounded-xl bg-[var(--card-bg)] p-3"><div className="text-[10px] font-bold uppercase tracking-widest text-[var(--text-muted)]">{label}</div><div className="mt-1 text-lg font-bold text-[var(--text-bright)]">{value}</div></div> }
