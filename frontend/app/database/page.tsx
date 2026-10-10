'use client'

import { FormEvent, Suspense, useEffect, useMemo, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { ArrowRight, Database, FolderPlus, HardDrive, LoaderCircle, Plus, Table2, X } from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import {
  bindDataProjectDataSpace,
  createDataProject,
  deleteDataProject,
  listDataProjects,
  listDataSpaces,
  saveDataProjectConnection,
} from '@/lib/api'
import type { DataProjectInfo, DataSpaceInfo, DBConnectionConfig, DBDialect } from '@/types'

export const dynamic = 'force-dynamic'

const DIALECTS: Array<{ value: DBDialect; label: string }> = [
  { value: 'mysql', label: 'MySQL' },
  { value: 'postgresql', label: 'PostgreSQL' },
  { value: 'sqlite', label: 'SQLite' },
  { value: 'duckdb', label: 'DuckDB' },
]

const DEFAULT_CONFIG: DBConnectionConfig = {
  dialect: 'mysql', host: '127.0.0.1', port: 3306, database: '', user: '', password: '',
}

export default function DatabasePage() {
  return <Suspense fallback={<PageLoading />}><DatabasePageContent /></Suspense>
}

function PageLoading() {
  return <AppShell><div className="grid min-h-0 flex-1 place-items-center text-sm text-[var(--text-muted)]"><span className="flex items-center gap-2"><LoaderCircle className="animate-spin" size={17} />正在加载数据项目…</span></div></AppShell>
}

function DatabasePageContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [projects, setProjects] = useState<DataProjectInfo[]>([])
  const [spaces, setSpaces] = useState<DataSpaceInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showCreate, setShowCreate] = useState(false)
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [source, setSource] = useState<'database' | 'dataspace'>('database')
  const [dataspaceId, setDataspaceId] = useState('')
  const [config, setConfig] = useState<DBConnectionConfig>(DEFAULT_CONFIG)
  const pendingDataSpaceId = searchParams.get('dataspace')
  const createRequested = searchParams.get('create') === '1'
  const readySpaces = useMemo(() => spaces.filter(space => space.last_task_status === 'done'), [spaces])

  const load = async () => {
    setLoading(true); setError(null)
    try {
      const [nextProjects, dataSpaces] = await Promise.all([listDataProjects(), listDataSpaces()])
      setProjects(nextProjects); setSpaces(dataSpaces.dataspaces)
    } catch (problem) { setError(problem instanceof Error ? problem.message : '加载数据项目失败') }
    finally { setLoading(false) }
  }

  useEffect(() => { void load() }, [])
  useEffect(() => {
    if (createRequested) setShowCreate(true)
    if (pendingDataSpaceId) { setShowCreate(true); setSource('dataspace'); setDataspaceId(pendingDataSpaceId) }
  }, [createRequested, pendingDataSpaceId])

  const closeCreate = () => {
    if (creating) return
    setShowCreate(false); setError(null)
    if (createRequested || pendingDataSpaceId) router.replace('/database')
  }

  const changeDialect = (dialect: DBDialect) => {
    setConfig(current => ({ ...current, dialect, port: dialect === 'mysql' ? 3306 : dialect === 'postgresql' ? 5432 : undefined }))
  }

  const handleCreate = async (event: FormEvent) => {
    event.preventDefault()
    if (!name.trim() || (source === 'dataspace' && !dataspaceId)) return
    setCreating(true); setError(null)
    let created: DataProjectInfo | null = null
    try {
      created = await createDataProject({ name: name.trim(), description: description.trim() || undefined })
      if (source === 'database') await saveDataProjectConnection(created.project_id, config)
      else await bindDataProjectDataSpace(created.project_id, dataspaceId)
      router.push(`/database/${encodeURIComponent(created.project_id)}`)
    } catch (problem) {
      if (created) { try { await deleteDataProject(created.project_id) } catch { /* preserve original error */ } }
      setError(problem instanceof Error ? problem.message : '创建数据项目失败')
    } finally { setCreating(false) }
  }

  const openProject = async (project: DataProjectInfo) => {
    if (!pendingDataSpaceId) { router.push(`/database/${encodeURIComponent(project.project_id)}`); return }
    setCreating(true); setError(null)
    try {
      await bindDataProjectDataSpace(project.project_id, pendingDataSpaceId)
      router.push(`/database/${encodeURIComponent(project.project_id)}`)
    } catch (problem) { setError(problem instanceof Error ? problem.message : '绑定到现有数据项目失败') }
    finally { setCreating(false) }
  }

  return <AppShell>
    <div className="min-h-0 flex-1 overflow-y-auto bg-[var(--bg)] px-5 py-7 lg:px-8"><div className="mx-auto max-w-6xl">
      <header className="flex flex-wrap items-start justify-between gap-5"><div><div className="text-xs font-bold uppercase tracking-[0.18em] text-[var(--brand)]">Projects</div><h1 className="mt-2 text-3xl font-bold tracking-[-0.04em] text-[var(--text-bright)]">数据项目</h1><p className="mt-2 max-w-2xl text-sm leading-6 text-[var(--text-muted)]">像代码项目一样组织数据工作：每个项目绑定一个数据源，项目中的会话共享同一份只读数据上下文。</p></div><button onClick={() => setShowCreate(true)} className="inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-sm font-bold text-white"><Plus size={16} />添加项目</button></header>
      {error && !showCreate && <ErrorBanner message={error} />}
      <section className="mt-7">{loading ? <div className="grid min-h-[240px] place-items-center text-sm text-[var(--text-muted)]"><span className="flex items-center gap-2"><LoaderCircle className="animate-spin" size={17} />正在加载数据项目…</span></div> : projects.length === 0 ? <button onClick={() => setShowCreate(true)} className="w-full rounded-2xl border border-dashed border-[var(--layer-border)] bg-[var(--surface)] px-6 py-16 text-center transition hover:border-[var(--brand)]"><Database className="mx-auto text-[var(--brand)]" size={30} /><h2 className="mt-4 text-lg font-bold text-[var(--text-bright)]">添加第一个数据项目</h2><p className="mx-auto mt-2 max-w-md text-sm text-[var(--text-muted)]">连接 MySQL、PostgreSQL、SQLite、DuckDB，或绑定已经构建完成的 DataSpace。</p></button> : <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{projects.map(project => <button key={project.project_id} disabled={creating} onClick={() => void openProject(project)} className="group rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-5 text-left transition hover:border-[var(--brand)] disabled:opacity-50"><div className="flex items-start gap-3"><div className="grid h-10 w-10 place-items-center rounded-xl bg-[var(--brand-light)] text-[var(--brand)]"><Database size={18} /></div><div className="min-w-0 flex-1"><h2 className="truncate text-base font-bold text-[var(--text-bright)]">{project.name}</h2><p className="mt-1 line-clamp-2 min-h-9 text-xs leading-5 text-[var(--text-muted)]">{project.description || '尚未添加项目说明'}</p></div></div><div className="mt-5 flex items-center justify-between text-xs text-[var(--text-muted)]"><span className="inline-flex items-center gap-1.5"><Table2 size={12} />{project.table_count ?? 0} 张表 · {project.source_kind === 'dataspace' ? 'DataSpace' : project.source_kind === 'database' ? '外部数据库' : '等待配置'}</span><ArrowRight size={14} className="text-[var(--brand)]" /></div></button>)}</div>}</section>
    </div></div>
    {showCreate && <div className="fixed inset-0 z-50 grid place-items-center bg-black/45 p-4 backdrop-blur-sm" onMouseDown={event => { if (event.target === event.currentTarget) closeCreate() }}>
      <form onSubmit={handleCreate} className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] shadow-2xl">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-[var(--layer-border)] bg-[var(--surface)] px-5 py-4"><div><h2 className="flex items-center gap-2 text-base font-bold text-[var(--text-bright)]"><FolderPlus size={17} className="text-[var(--brand)]" />添加数据项目</h2><p className="mt-1 text-xs text-[var(--text-muted)]">创建项目时直接绑定主数据源。</p></div><button type="button" onClick={closeCreate} className="grid h-8 w-8 place-items-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--card-bg)]"><X size={16} /></button></div>
        <div className="space-y-5 p-5">
          {error && <ErrorBanner message={error} compact />}
          <div className="grid gap-3 md:grid-cols-2"><Field label="项目名称"><input autoFocus required value={name} onChange={event => setName(event.target.value)} placeholder="例如：零售经营分析" className={inputClass} /></Field><Field label="说明（可选）"><input value={description} onChange={event => setDescription(event.target.value)} placeholder="这个项目用于什么分析" className={inputClass} /></Field></div>
          <div><div className="text-xs font-bold text-[var(--text-bright)]">选择主数据源</div><div className="mt-2 grid grid-cols-2 gap-3"><SourceButton active={source === 'database'} icon={<Database size={17} />} title="连接数据库" detail="MySQL、PostgreSQL、SQLite、DuckDB" onClick={() => setSource('database')} /><SourceButton active={source === 'dataspace'} icon={<HardDrive size={17} />} title="绑定 DataSpace" detail="复用已经构建的本地数据空间" onClick={() => setSource('dataspace')} /></div></div>
          {source === 'database' ? <DatabaseFields config={config} setConfig={setConfig} changeDialect={changeDialect} /> : <Field label="DataSpace"><select required value={dataspaceId} onChange={event => setDataspaceId(event.target.value)} className={inputClass}><option value="">选择已构建的数据空间</option>{readySpaces.map(space => <option key={space.id} value={space.id}>{space.name}</option>)}</select>{readySpaces.length === 0 && <p className="mt-2 text-xs text-[var(--text-muted)]">还没有构建完成的 DataSpace，可以先到“数据空间”导入 CSV。</p>}</Field>}
        </div>
        <div className="sticky bottom-0 flex justify-end gap-2 border-t border-[var(--layer-border)] bg-[var(--surface)] px-5 py-4"><button type="button" onClick={closeCreate} className="rounded-xl border border-[var(--border)] px-4 py-2.5 text-xs font-bold text-[var(--text)]">取消</button><button disabled={creating || !name.trim() || (source === 'dataspace' && !dataspaceId)} className="inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white disabled:opacity-50">{creating && <LoaderCircle size={14} className="animate-spin" />}{creating ? '正在验证并创建…' : '创建并绑定'}</button></div>
      </form>
    </div>}
  </AppShell>
}

function DatabaseFields({ config, setConfig, changeDialect }: { config: DBConnectionConfig; setConfig: React.Dispatch<React.SetStateAction<DBConnectionConfig>>; changeDialect: (dialect: DBDialect) => void }) {
  return <div className="rounded-2xl border border-[var(--layer-border)] bg-[var(--card-bg)] p-4"><div className="flex flex-wrap gap-2">{DIALECTS.map(item => <button key={item.value} type="button" onClick={() => changeDialect(item.value)} className={`rounded-lg border px-3 py-2 text-xs font-bold ${config.dialect === item.value ? 'border-[var(--brand)] bg-[var(--brand-light)] text-[var(--brand)]' : 'border-[var(--border)] text-[var(--text-muted)]'}`}>{item.label}</button>)}</div>{config.dialect === 'sqlite' || config.dialect === 'duckdb' ? <div className="mt-4"><Field label="数据库文件"><input required value={config.file ?? ''} onChange={event => setConfig(current => ({ ...current, file: event.target.value }))} placeholder="D:\\data\\warehouse.duckdb" className={inputClass} /></Field></div> : <div className="mt-4 grid gap-3"><div className="grid grid-cols-[1fr_120px] gap-3"><Field label="主机"><input required value={config.host ?? ''} onChange={event => setConfig(current => ({ ...current, host: event.target.value }))} placeholder="127.0.0.1" className={inputClass} /></Field><Field label="端口"><input required type="number" value={config.port ?? ''} onChange={event => setConfig(current => ({ ...current, port: Number(event.target.value) || undefined }))} className={inputClass} /></Field></div><Field label="数据库"><input required value={config.database ?? ''} onChange={event => setConfig(current => ({ ...current, database: event.target.value }))} placeholder="database_name" className={inputClass} /></Field><div className="grid grid-cols-2 gap-3"><Field label="用户名"><input required value={config.user ?? ''} onChange={event => setConfig(current => ({ ...current, user: event.target.value }))} placeholder="readonly_user" className={inputClass} /></Field><Field label="密码"><input type="password" value={config.password ?? ''} onChange={event => setConfig(current => ({ ...current, password: event.target.value }))} placeholder="可留空" className={inputClass} /></Field></div></div>}<p className="mt-3 text-[11px] leading-5 text-[var(--text-muted)]">创建时会验证连接并读取 Schema；后续查询仍经过 OpsMind 的只读 SQL 安全链。</p></div>
}

const inputClass = 'w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] px-3 py-2.5 text-sm text-[var(--text-bright)] outline-none focus:border-[var(--brand)]'
function Field({ label, children }: { label: string; children: React.ReactNode }) { return <label className="grid gap-1.5 text-xs font-semibold text-[var(--text-muted)]"><span>{label}</span>{children}</label> }
function SourceButton({ active, icon, title, detail, onClick }: { active: boolean; icon: React.ReactNode; title: string; detail: string; onClick: () => void }) { return <button type="button" onClick={onClick} className={`rounded-xl border p-3 text-left transition ${active ? 'border-[var(--brand)] bg-[var(--brand-light)]' : 'border-[var(--border)] bg-[var(--card-bg)]'}`}><span className={`flex items-center gap-2 text-sm font-bold ${active ? 'text-[var(--brand)]' : 'text-[var(--text-bright)]'}`}>{icon}{title}</span><span className="mt-1 block text-[11px] text-[var(--text-muted)]">{detail}</span></button> }
function ErrorBanner({ message, compact = false }: { message: string; compact?: boolean }) { return <div className={`${compact ? '' : 'mt-5'} rounded-xl border border-[rgba(248,113,113,0.3)] bg-[rgba(248,113,113,0.08)] px-4 py-3 text-sm text-[var(--error)]`}>{message}</div> }
