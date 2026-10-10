'use client'

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useRouter } from 'next/navigation'
import {
  ArrowRight,
  Bot,
  Braces,
  Columns3,
  Database,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  Search,
  Sparkles,
  Table2,
} from 'lucide-react'
import { createDataProjectSession, getDataProject, getDataProjectConnection, getDataProjectSchema } from '@/lib/api'
import type { DataProjectInfo, DBConnectionInfo, DBSchemaColumn, DBSchemaResponse, DBSchemaTable } from '@/types'

type LoadState = 'idle' | 'loading' | 'ready' | 'error'

function cellText(value: unknown): string {
  if (value === null || value === undefined) return 'NULL'
  if (typeof value === 'object') {
    try { return JSON.stringify(value) } catch { return String(value) }
  }
  return String(value)
}

function tableMatches(table: DBSchemaTable, query: string): boolean {
  const needle = query.trim().toLocaleLowerCase()
  if (!needle) return true
  return table.table.toLocaleLowerCase().includes(needle)
    || table.columns.some(column => column.name.toLocaleLowerCase().includes(needle))
}

function agentPrompt(table: DBSchemaTable, goal?: string): string {
  const fields = table.columns
    .slice(0, 80)
    .map(column => `${column.name} (${column.type}${column.is_primary ? ', PK' : ''}${column.nullable ? ', nullable' : ''})`)
    .join('、')
  const omitted = Math.max(0, table.columns.length - 80)
  const objective = goal?.trim() || '解释这张表的业务含义、核心字段、可用分析维度和需要注意的数据质量问题'
  return `请调查数据库表 ${table.table}。目标：${objective}。已知字段：${fields}${omitted ? `；另有 ${omitted} 个字段未在此列出` : ''}。请先核对真实 Schema，再通过只读查询获取证据；不要修改数据库。`
}

function TypeBadge({ column }: { column: DBSchemaColumn }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--layer-border)] bg-[var(--card-bg)] px-2 py-1 text-[11px] text-[var(--text-muted)]">
      {column.is_primary && <KeyRound size={10} className="text-[var(--warning)]" />}
      {column.type}
    </span>
  )
}

export function DatabaseExplorer({ projectId }: { projectId: string }) {
  const router = useRouter()
  const [project, setProject] = useState<DataProjectInfo | null>(null)
  const [connection, setConnection] = useState<DBConnectionInfo | null>(null)
  const [schema, setSchema] = useState<DBSchemaResponse | null>(null)
  const [loadState, setLoadState] = useState<LoadState>('idle')
  const [error, setError] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [selectedTableName, setSelectedTableName] = useState<string | null>(null)
  const [agentGoal, setAgentGoal] = useState('')
  const loadRevision = useRef(0)

  const loadDatabase = async () => {
    const revision = ++loadRevision.current
    setLoadState('loading')
    setError(null)
    setSchema(null)
    setConnection(null)
    try {
      const nextProject = await getDataProject(projectId)
      if (revision !== loadRevision.current) return
      setProject(nextProject)
      if (!nextProject.source_kind) {
        setLoadState('ready')
        return
      }
      const info = await getDataProjectConnection(projectId)
      if (revision !== loadRevision.current) return
      setConnection(info)
      if (!info.connected) {
        setLoadState('ready')
        return
      }
      const nextSchema = await getDataProjectSchema(projectId)
      if (revision !== loadRevision.current) return
      setSchema(nextSchema)
      setSelectedTableName(current => (
        current && nextSchema.tables.some(table => table.table === current)
          ? current
          : nextSchema.tables[0]?.table ?? null
      ))
      setLoadState('ready')
    } catch (problem) {
      if (revision !== loadRevision.current) return
      setError(problem instanceof Error ? problem.message : '数据库信息加载失败')
      setLoadState('error')
    }
  }

  useEffect(() => {
    void loadDatabase()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])

  const filteredTables = useMemo(
    () => (schema?.tables ?? []).filter(table => tableMatches(table, search)),
    [schema, search],
  )
  const selectedTable = useMemo(
    () => schema?.tables.find(table => table.table === selectedTableName) ?? null,
    [schema, selectedTableName],
  )
  const totalColumns = useMemo(
    () => (schema?.tables ?? []).reduce((sum, table) => sum + table.columns.length, 0),
    [schema],
  )
  const primaryKeyCount = useMemo(
    () => (schema?.tables ?? []).reduce((sum, table) => sum + table.columns.filter(column => column.is_primary).length, 0),
    [schema],
  )

  const openAgent = async (table: DBSchemaTable, goal?: string) => {
    try {
      const created = await createDataProjectSession(projectId)
      sessionStorage.setItem('opsmind-agent-draft', JSON.stringify({
      sessionId: created.session_id,
      query: agentPrompt(table, goal),
      mode: 'investigate',
    }))
      router.push(`/chat?session=${encodeURIComponent(created.session_id)}`)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '无法创建项目会话')
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-[var(--bg)]">
        <header className="flex flex-wrap items-center gap-4 border-b border-[var(--layer-border)] px-6 py-4">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-[color-mix(in_srgb,var(--brand)_25%,transparent)] bg-[var(--brand-light)] text-[var(--brand)]">
              <Database size={19} />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-[17px] font-bold tracking-[-0.025em] text-[var(--text-bright)]">{project?.name ?? '数据项目'}</h1>
              <p className="mt-0.5 text-xs text-[var(--text-muted)]">只读浏览真实结构，分析和查询交给 Agent</p>
            </div>
          </div>
          <button
            type="button"
            disabled={loadState === 'loading'}
            onClick={() => void loadDatabase()}
            className="inline-flex h-9 items-center gap-2 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 text-xs font-semibold text-[var(--text)] transition hover:bg-[var(--surface-high)] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <RefreshCw size={13} className={loadState === 'loading' ? 'animate-spin' : ''} /> 刷新
          </button>
        </header>

        {loadState === 'loading' ? (
          <div className="grid flex-1 place-items-center text-sm text-[var(--text-muted)]"><span className="flex items-center gap-2"><LoaderCircle size={18} className="animate-spin" />正在读取数据库结构…</span></div>
        ) : error ? (
          <EmptyState icon={<RefreshCw size={24} />} title="数据库结构加载失败" detail={error} action={() => void loadDatabase()} actionLabel="重新加载" />
        ) : !connection?.connected ? (
          <EmptyState icon={<Database size={26} />} title="项目尚未绑定数据源" detail="先在数据项目中连接数据库或绑定数据空间，然后即可只读浏览表结构。" action={() => router.push(`/database/${encodeURIComponent(projectId)}`)} actionLabel="配置数据源" />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-4 lg:p-5">
            <section className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Metric label="当前数据库" value={connection.display_name ?? schema?.database ?? connection.database ?? connection.dialect ?? '已连接'} hint={schema?.dialect ?? connection.dialect ?? 'database'} />
              <Metric label="数据表" value={String(schema?.table_count ?? 0)} hint="可供 Agent 调查" />
              <Metric label="字段" value={String(totalColumns)} hint="已读取结构" />
              <Metric label="主键" value={String(primaryKeyCount)} hint="关系识别线索" />
            </section>

            <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
              <aside className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)]">
                <div className="border-b border-[var(--layer-border)] p-3">
                  <div className="relative">
                    <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-[var(--text-muted)]" />
                    <input value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索表或字段" className="w-full rounded-xl border border-[var(--border)] bg-[var(--bg)] py-2 pl-9 pr-3 text-xs text-[var(--text-bright)] outline-none placeholder:text-[var(--text-muted)] focus:border-[var(--brand)]" />
                  </div>
                </div>
                <div className="min-h-0 flex-1 overflow-y-auto p-2">
                  {filteredTables.length === 0 ? <p className="p-5 text-center text-xs text-[var(--text-muted)]">没有匹配的数据表</p> : filteredTables.map(table => {
                    const active = table.table === selectedTableName
                    return (
                      <button key={table.table} type="button" onClick={() => setSelectedTableName(table.table)} className={`mb-1 flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition ${active ? 'border-[color-mix(in_srgb,var(--brand)_28%,transparent)] bg-[var(--brand-light)]' : 'border-transparent hover:bg-[var(--surface-high)]'}`}>
                        <Table2 size={15} className={active ? 'text-[var(--brand)]' : 'text-[var(--text-muted)]'} />
                        <span className="min-w-0 flex-1"><strong className="block truncate text-xs font-semibold text-[var(--text-bright)]">{table.table}</strong><small className="mt-0.5 block text-[10px] text-[var(--text-muted)]">{table.columns.length} 个字段 · {table.sample_rows.length} 行预览</small></span>
                      </button>
                    )
                  })}
                </div>
              </aside>

              <main className="min-h-0 overflow-y-auto rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)]">
                {!selectedTable ? <div className="grid h-full min-h-[360px] place-items-center text-sm text-[var(--text-muted)]">选择一张表查看详情</div> : (
                  <div className="p-4 lg:p-5">
                    <div className="flex flex-wrap items-start gap-4">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 text-[11px] font-bold uppercase tracking-[0.12em] text-[var(--brand)]"><Table2 size={12} /> Table</div>
                        <h2 className="mt-1 break-all text-xl font-bold tracking-[-0.03em] text-[var(--text-bright)]">{selectedTable.table}</h2>
                        <p className="mt-1 text-xs text-[var(--text-muted)]">{selectedTable.columns.length} 个字段 · {selectedTable.primary_keys.length ? `主键 ${selectedTable.primary_keys.join(', ')}` : '未识别主键'}</p>
                      </div>
                      <button type="button" onClick={() => openAgent(selectedTable)} className="inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white shadow-lg shadow-blue-500/10 transition hover:bg-[var(--brand-hover)]"><Sparkles size={14} /> 让 Agent 理解此表</button>
                    </div>

                    <section className="mt-5 overflow-hidden rounded-xl border border-[var(--layer-border)]">
                      <div className="flex items-center gap-2 border-b border-[var(--layer-border)] bg-[var(--card-bg)] px-4 py-3 text-xs font-bold text-[var(--text-bright)]"><Columns3 size={14} className="text-[var(--brand)]" />字段结构</div>
                      <div className="overflow-x-auto">
                        <table className="w-full min-w-[680px] text-left text-xs">
                          <thead className="bg-[var(--bg)] text-[var(--text-muted)]"><tr><th className="px-4 py-2.5 font-medium">字段</th><th className="px-4 py-2.5 font-medium">类型</th><th className="px-4 py-2.5 font-medium">约束</th><th className="px-4 py-2.5 font-medium">说明</th></tr></thead>
                          <tbody>{selectedTable.columns.map(column => <tr key={column.name} className="border-t border-[var(--layer-border)] hover:bg-[var(--card-bg)]"><td className="px-4 py-3 font-mono font-semibold text-[var(--text-bright)]">{column.name}</td><td className="px-4 py-3"><TypeBadge column={column} /></td><td className="px-4 py-3 text-[var(--text-muted)]">{column.is_primary ? 'PRIMARY KEY' : column.nullable ? '可为空' : '非空'}</td><td className="max-w-[320px] px-4 py-3 text-[var(--text-muted)]">{column.comment || '—'}</td></tr>)}</tbody>
                        </table>
                      </div>
                    </section>

                    <section className="mt-4 overflow-hidden rounded-xl border border-[var(--layer-border)]">
                      <div className="flex items-center gap-2 border-b border-[var(--layer-border)] bg-[var(--card-bg)] px-4 py-3 text-xs font-bold text-[var(--text-bright)]"><Braces size={14} className="text-[var(--brand)]" />只读样例 <span className="ml-auto font-normal text-[var(--text-muted)]">连接时读取的有限样例</span></div>
                      {selectedTable.sample_rows.length === 0 ? <div className="px-4 py-8 text-center text-xs text-[var(--text-muted)]">当前 Schema 信息没有包含样例数据</div> : <div className="overflow-auto"><table className="w-full min-w-max text-left text-xs"><thead className="sticky top-0 bg-[var(--bg)] text-[var(--text-muted)]"><tr><th className="px-3 py-2.5 font-medium">#</th>{selectedTable.columns.map(column => <th key={column.name} className="px-3 py-2.5 font-medium">{column.name}</th>)}</tr></thead><tbody>{selectedTable.sample_rows.map((row, rowIndex) => <tr key={rowIndex} className="border-t border-[var(--layer-border)] hover:bg-[var(--card-bg)]"><td className="px-3 py-2.5 text-[var(--text-muted)]">{rowIndex + 1}</td>{selectedTable.columns.map(column => { const value = row[column.name]; const isNull = value === null || value === undefined; return <td key={column.name} title={cellText(value)} className={`max-w-[260px] truncate px-3 py-2.5 font-mono ${isNull ? 'italic text-[var(--text-muted)]' : 'text-[var(--text)]'}`}>{cellText(value)}</td> })}</tr>)}</tbody></table></div>}
                    </section>

                    <section className="mt-4 rounded-xl border border-[color-mix(in_srgb,var(--brand)_20%,var(--layer-border))] bg-[var(--brand-light)] p-4">
                      <div className="flex items-center gap-2 text-xs font-bold text-[var(--text-bright)]"><Bot size={15} className="text-[var(--brand)]" />交给 Agent 调查</div>
                      <p className="mt-1.5 text-xs leading-5 text-[var(--text-muted)]">描述你想了解的内容。Agent 会核对 Schema，并通过受限的只读查询获取证据。</p>
                      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                        <input value={agentGoal} onChange={event => setAgentGoal(event.target.value)} onKeyDown={event => { if (event.key === 'Enter') openAgent(selectedTable, agentGoal) }} placeholder="例如：分析这个表的时间范围、核心指标和异常数据" className="min-w-0 flex-1 rounded-xl border border-[var(--border)] bg-[var(--surface)] px-3 py-2.5 text-xs text-[var(--text-bright)] outline-none placeholder:text-[var(--text-muted)] focus:border-[var(--brand)]" />
                        <button type="button" onClick={() => openAgent(selectedTable, agentGoal)} className="inline-flex items-center justify-center gap-2 rounded-xl border border-[color-mix(in_srgb,var(--brand)_30%,transparent)] bg-[var(--surface)] px-4 py-2.5 text-xs font-bold text-[var(--brand)] transition hover:bg-[var(--surface-high)]">开始调查 <ArrowRight size={13} /></button>
                      </div>
                    </section>
                  </div>
                )}
              </main>
            </div>
          </div>
        )}
    </div>
  )
}

function Metric({ label, value, hint }: { label: string; value: string; hint: string }) {
  return <div className="min-w-0 rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-3.5"><div className="text-[10px] font-bold uppercase tracking-[0.1em] text-[var(--text-muted)]">{label}</div><strong className="mt-1.5 block truncate text-lg text-[var(--text-bright)]">{value}</strong><small className="mt-1 block truncate text-[10px] text-[var(--text-muted)]">{hint}</small></div>
}

function EmptyState({ icon, title, detail, action, actionLabel }: { icon: ReactNode; title: string; detail: string; action: () => void; actionLabel: string }) {
  return <div className="grid flex-1 place-items-center p-6"><div className="max-w-md rounded-2xl border border-[var(--layer-border)] bg-[var(--surface)] p-8 text-center"><div className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-[var(--brand-light)] text-[var(--brand)]">{icon}</div><h2 className="mt-4 text-base font-bold text-[var(--text-bright)]">{title}</h2><p className="mt-2 text-xs leading-6 text-[var(--text-muted)]">{detail}</p><button type="button" onClick={action} className="mt-5 inline-flex items-center gap-2 rounded-xl bg-[var(--brand)] px-4 py-2.5 text-xs font-bold text-white">{actionLabel}<ArrowRight size={13} /></button></div></div>
}
