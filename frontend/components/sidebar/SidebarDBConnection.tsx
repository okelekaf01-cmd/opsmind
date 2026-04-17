'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { CheckCircle2, ChevronRight, Database, Plug, PlugZap, RefreshCcw, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import {
  disconnectDB,
  getDBConnection,
  getDBSchema,
  saveDBConnection,
  testDBConnection,
} from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { cn } from '@/lib/utils'
import type {
  DBConnectionConfig,
  DBConnectionInfo,
  DBDialect,
  DBSchemaResponse,
  DBSchemaTable,
} from '@/types'

const DIALECTS: Array<{ value: DBDialect; label: string; needsFile: boolean }> = [
  { value: 'mysql',      label: 'MySQL',      needsFile: false },
  { value: 'postgresql', label: 'PostgreSQL', needsFile: false },
  { value: 'sqlite',     label: 'SQLite',     needsFile: true  },
  { value: 'duckdb',     label: 'DuckDB',     needsFile: true  },
]

const DEFAULT_FORM: DBConnectionConfig = {
  dialect: 'mysql',
  host: '127.0.0.1',
  port: 3306,
  user: '',
  password: '',
  database: '',
  file: '',
  display_name: '',
}

function buildConfigForSubmit(form: DBConnectionConfig): DBConnectionConfig {
  const meta = DIALECTS.find(d => d.value === form.dialect)
  const payload: DBConnectionConfig = { dialect: form.dialect }
  if (form.display_name?.trim()) payload.display_name = form.display_name.trim()
  if (meta?.needsFile) {
    payload.file = form.file?.trim() || ''
  } else {
    if (form.host?.trim())     payload.host     = form.host.trim()
    if (form.port)             payload.port     = Number(form.port)
    if (form.user?.trim())     payload.user     = form.user.trim()
    if (form.password?.length) payload.password = form.password
    if (form.database?.trim()) payload.database = form.database.trim()
  }
  return payload
}

type FeedbackKind = 'idle' | 'testing' | 'saving' | 'ok' | 'error'

interface Feedback {
  kind: FeedbackKind
  message?: string
  tables?: string[]
  elapsed_ms?: number
}

export function SidebarDBConnection({ defaultOpen = false }: { defaultOpen?: boolean } = {}) {
  const { state } = useAppContext()
  const activeSessionId = state.activeSessionId

  const [isOpen,      setIsOpen]      = useState(defaultOpen)
  const [form,        setForm]        = useState<DBConnectionConfig>(DEFAULT_FORM)
  const [connection,  setConnection]  = useState<DBConnectionInfo | null>(null)
  const [schema,      setSchema]      = useState<DBSchemaResponse | null>(null)
  const [feedback,    setFeedback]    = useState<Feedback>({ kind: 'idle' })
  const [showSchema,  setShowSchema]  = useState(false)

  const dialectMeta = useMemo(
    () => DIALECTS.find(d => d.value === form.dialect) ?? DIALECTS[0],
    [form.dialect],
  )

  const refreshConnection = useCallback(async (sid: string) => {
    try {
      const info = await getDBConnection(sid)
      setConnection(info)
    } catch {
      setConnection(null)
    }
  }, [])

  useEffect(() => {
    if (!activeSessionId) {
      setConnection(null)
      setSchema(null)
      return
    }
    refreshConnection(activeSessionId)
    setSchema(null)
    setShowSchema(false)
    setFeedback({ kind: 'idle' })
  }, [activeSessionId, refreshConnection])

  const patch = (next: Partial<DBConnectionConfig>) =>
    setForm(prev => ({ ...prev, ...next }))

  const onSelectDialect = (dialect: DBDialect) => {
    const base = DIALECTS.find(d => d.value === dialect)
    const defaultPort = dialect === 'mysql' ? 3306 : dialect === 'postgresql' ? 5432 : undefined
    setForm(prev => ({
      ...prev,
      dialect,
      port: base?.needsFile ? undefined : defaultPort ?? prev.port,
    }))
    setFeedback({ kind: 'idle' })
  }

  const handleTest = async () => {
    setFeedback({ kind: 'testing' })
    try {
      const res = await testDBConnection(buildConfigForSubmit(form))
      if (!res.success) {
        setFeedback({ kind: 'error', message: res.error ?? '连接测试失败' })
        return
      }
      setFeedback({
        kind: 'ok',
        message: `连接成功（${res.elapsed_ms ?? '-'} ms）`,
        tables: res.tables ?? [],
        elapsed_ms: res.elapsed_ms ?? undefined,
      })
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : '连接失败',
      })
    }
  }

  const handleSave = async () => {
    if (!activeSessionId) {
      setFeedback({ kind: 'error', message: '请先选择一个对话会话' })
      return
    }
    setFeedback({ kind: 'saving' })
    try {
      const info = await saveDBConnection(activeSessionId, buildConfigForSubmit(form))
      setConnection(info)
      setFeedback({ kind: 'ok', message: `已保存连接并切换到 DB 模式（共 ${info.table_count ?? 0} 张表）` })
      setSchema(null)
      setShowSchema(false)
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : '保存连接失败',
      })
    }
  }

  const handleDisconnect = async () => {
    if (!activeSessionId) return
    try {
      await disconnectDB(activeSessionId)
      setConnection({ connected: false })
      setSchema(null)
      setShowSchema(false)
      setFeedback({ kind: 'ok', message: '已断开并切回 file 模式' })
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : '断开失败',
      })
    }
  }

  const handleLoadSchema = async () => {
    if (!activeSessionId) return
    setFeedback({ kind: 'testing', message: '正在拉取 schema...' })
    try {
      const s = await getDBSchema(activeSessionId)
      setSchema(s)
      setShowSchema(true)
      setFeedback({ kind: 'ok', message: `已加载 ${s.table_count} 张表` })
    } catch (err) {
      setFeedback({
        kind: 'error',
        message: err instanceof Error ? err.message : '拉取 schema 失败',
      })
    }
  }

  const isConnected = !!connection?.connected

  return (
    <section className="px-3 py-2">
      <button
        onClick={() => setIsOpen(p => !p)}
        className="flex w-full items-center gap-2 text-left text-[11px] font-semibold uppercase tracking-widest text-[var(--text-muted)] transition-colors hover:text-[var(--text)] focus-visible:outline-none"
      >
        <Database className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">数据库连接</span>
        {isConnected && (
          <span className="rounded-full bg-[color-mix(in_srgb,var(--brand)_14%,transparent)] px-2 py-[2px] text-[10px] font-semibold text-[var(--brand)]">
            DB 模式
          </span>
        )}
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
            key="db-conn"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            className="overflow-hidden"
          >
            <div className="mt-2 space-y-3 text-[13px] text-[var(--text)]">
              {!activeSessionId && (
                <p className="text-[12px] text-[var(--text-muted)]">请先创建或选择一个对话会话</p>
              )}

              {isConnected && connection ? (
                <div className="rounded-lg border border-[var(--border)] bg-[var(--surface-high)] p-3">
                  <div className="flex items-center gap-2 text-[13px] font-semibold text-[var(--text-bright)]">
                    <PlugZap className="h-4 w-4 text-[var(--brand)]" />
                    {connection.display_name ?? `${connection.dialect} 数据库`}
                  </div>
                  <dl className="mt-2 space-y-1 text-[12px] text-[var(--text-muted)]">
                    <div className="flex justify-between gap-2">
                      <dt>方言</dt><dd className="truncate text-[var(--text)]">{connection.dialect}</dd>
                    </div>
                    {connection.database && (
                      <div className="flex justify-between gap-2">
                        <dt>数据库</dt><dd className="truncate text-[var(--text)]">{connection.database}</dd>
                      </div>
                    )}
                    {connection.host && (
                      <div className="flex justify-between gap-2">
                        <dt>主机</dt><dd className="truncate text-[var(--text)]">{connection.host}{connection.port ? `:${connection.port}` : ''}</dd>
                      </div>
                    )}
                    {connection.file && (
                      <div className="flex justify-between gap-2">
                        <dt>文件</dt><dd className="truncate text-[var(--text)]">{connection.file}</dd>
                      </div>
                    )}
                    {typeof connection.table_count === 'number' && (
                      <div className="flex justify-between gap-2">
                        <dt>表数量</dt><dd className="text-[var(--text)]">{connection.table_count}</dd>
                      </div>
                    )}
                  </dl>

                  <div className="mt-3 flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" className="h-7 text-[12px]" onClick={handleLoadSchema}>
                      <RefreshCcw className="mr-1 h-3 w-3" />
                      查看 Schema
                    </Button>
                    <Button size="sm" variant="ghost" className="h-7 text-[12px] text-[var(--error)] hover:bg-[rgba(248,113,113,0.1)]" onClick={handleDisconnect}>
                      断开
                    </Button>
                  </div>

                  {showSchema && schema && (
                    <div className="mt-3 max-h-[240px] overflow-auto rounded-md border border-[var(--border)] bg-[var(--surface)] p-2 text-[11px] text-[var(--text)]">
                      {schema.tables.map((t: DBSchemaTable) => (
                        <details key={t.table} className="mb-1">
                          <summary className="cursor-pointer font-semibold text-[var(--text-bright)]">
                            {t.table}
                            <span className="ml-2 font-normal text-[var(--text-muted)]">
                              {t.columns.length} cols
                            </span>
                          </summary>
                          <ul className="ml-4 mt-1 space-y-[2px]">
                            {t.columns.map(c => (
                              <li key={c.name} className="font-mono text-[11px] text-[var(--text-muted)]">
                                <span className="text-[var(--text)]">{c.name}</span>
                                <span className="mx-1">·</span>
                                <span>{c.type}</span>
                                {c.is_primary && <span className="ml-1 text-[var(--brand)]">PK</span>}
                              </li>
                            ))}
                          </ul>
                        </details>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-1">
                    {DIALECTS.map(d => (
                      <button
                        key={d.value}
                        type="button"
                        onClick={() => onSelectDialect(d.value)}
                        className={cn(
                          'rounded-md border px-2 py-1 text-[11px] font-semibold transition-colors',
                          form.dialect === d.value
                            ? 'border-[color-mix(in_srgb,var(--brand)_40%,transparent)] bg-[color-mix(in_srgb,var(--brand)_12%,transparent)] text-[var(--text-bright)]'
                            : 'border-[var(--border)] text-[var(--text-muted)] hover:text-[var(--text)]',
                        )}
                      >
                        {d.label}
                      </button>
                    ))}
                  </div>

                  <Input
                    placeholder="显示名称（可选）"
                    value={form.display_name ?? ''}
                    onChange={e => patch({ display_name: e.target.value })}
                    className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px]"
                  />

                  {dialectMeta.needsFile ? (
                    <Input
                      placeholder={form.dialect === 'sqlite' ? '/path/to/file.db' : '/path/to/file.duckdb'}
                      value={form.file ?? ''}
                      onChange={e => patch({ file: e.target.value })}
                      className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                    />
                  ) : (
                    <>
                      <div className="grid grid-cols-3 gap-2">
                        <Input
                          placeholder="host"
                          value={form.host ?? ''}
                          onChange={e => patch({ host: e.target.value })}
                          className="col-span-2 h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                        />
                        <Input
                          type="number"
                          placeholder="port"
                          value={form.port ?? ''}
                          onChange={e => patch({ port: e.target.value ? Number(e.target.value) : undefined })}
                          className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                        />
                      </div>
                      <Input
                        placeholder="database"
                        value={form.database ?? ''}
                        onChange={e => patch({ database: e.target.value })}
                        className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                      />
                      <div className="grid grid-cols-2 gap-2">
                        <Input
                          placeholder="user"
                          value={form.user ?? ''}
                          onChange={e => patch({ user: e.target.value })}
                          className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                        />
                        <Input
                          type="password"
                          placeholder="password"
                          value={form.password ?? ''}
                          onChange={e => patch({ password: e.target.value })}
                          className="h-8 border-[var(--border)] bg-[var(--surface)] text-[12px] font-mono"
                        />
                      </div>
                    </>
                  )}

                  <div className="flex flex-wrap gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-7 text-[12px]"
                      onClick={handleTest}
                      disabled={feedback.kind === 'testing' || feedback.kind === 'saving'}
                    >
                      <Plug className="mr-1 h-3 w-3" />
                      测试连接
                    </Button>
                    <Button
                      size="sm"
                      className="h-7 text-[12px]"
                      onClick={handleSave}
                      disabled={!activeSessionId || feedback.kind === 'saving' || feedback.kind === 'testing'}
                    >
                      <PlugZap className="mr-1 h-3 w-3" />
                      连接并切到 DB 模式
                    </Button>
                  </div>
                </div>
              )}

              {feedback.kind === 'ok' && (
                <div className="flex items-start gap-2 rounded-md border border-[color-mix(in_srgb,var(--brand)_30%,transparent)] bg-[color-mix(in_srgb,var(--brand)_6%,transparent)] px-2 py-[6px] text-[12px] text-[var(--text-bright)]">
                  <CheckCircle2 className="mt-[2px] h-3.5 w-3.5 text-[var(--brand)]" />
                  <div className="flex-1">
                    <div>{feedback.message}</div>
                    {feedback.tables && feedback.tables.length > 0 && (
                      <div className="mt-1 truncate text-[11px] text-[var(--text-muted)]">
                        表：{feedback.tables.slice(0, 8).join(', ')}
                        {feedback.tables.length > 8 ? '…' : ''}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {feedback.kind === 'error' && (
                <div className="flex items-start gap-2 rounded-md border border-[rgba(248,113,113,0.3)] bg-[rgba(248,113,113,0.08)] px-2 py-[6px] text-[12px] text-[var(--error)]">
                  <XCircle className="mt-[2px] h-3.5 w-3.5" />
                  <span className="flex-1 break-words">{feedback.message}</span>
                </div>
              )}

              {(feedback.kind === 'testing' || feedback.kind === 'saving') && (
                <p className="text-[12px] text-[var(--text-muted)]">
                  {feedback.message ?? (feedback.kind === 'testing' ? '正在测试连接...' : '正在保存...')}
                </p>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}
