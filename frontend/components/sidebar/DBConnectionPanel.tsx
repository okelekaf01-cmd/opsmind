'use client'

import type { CSSProperties, ReactNode } from 'react'
import { useEffect, useMemo, useState } from 'react'
import { Database, PlugZap, RefreshCw, ShieldCheck, Unplug } from 'lucide-react'
import {
  getDBConnection,
  removeDBConnection,
  setDBConnection,
  testDBConnection,
} from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type {
  DBConnectionDraft,
  DBConnectionInfo,
  DBTestResponse,
} from '@/types'

const DEFAULT_FORM: DBConnectionDraft = {
  name: '',
  db_type: 'mysql',
  host: '',
  port: 3306,
  database: '',
  username: '',
  password: '',
}

export function DBConnectionPanel() {
  const { state } = useAppContext()
  const sessionId = state.activeSessionId

  const [form, setForm] = useState<DBConnectionDraft>(DEFAULT_FORM)
  const [savedConnection, setSavedConnection] = useState<DBConnectionInfo | null>(null)
  const [isExpanded, setIsExpanded] = useState(false)
  const [isBusy, setIsBusy] = useState(false)
  const [testResult, setTestResult] = useState<DBTestResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!sessionId) {
      setSavedConnection(null)
      setIsExpanded(false)
      setTestResult(null)
      setError(null)
      return
    }

    let cancelled = false
    setError(null)
    setTestResult(null)
    getDBConnection(sessionId)
      .then(connection => {
        if (cancelled) return
        setSavedConnection(connection)
        setIsExpanded(false)
        if (connection) {
          setForm({
            ...DEFAULT_FORM,
            ...connection,
            password: '',
          })
        } else {
          setForm(DEFAULT_FORM)
        }
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : '加载数据库连接失败')
      })

    return () => {
      cancelled = true
    }
  }, [sessionId])

  const isSQLite = form.db_type === 'sqlite'
  const canSubmit = useMemo(() => {
    if (!sessionId) return false
    if (!form.name.trim() || !form.host.trim()) return false
    if (isSQLite) return true
    return !!(form.database?.trim() && form.username?.trim() && form.password?.trim())
  }, [form, isSQLite, sessionId])

  const updateForm = <K extends keyof DBConnectionDraft>(key: K, value: DBConnectionDraft[K]) => {
    setForm(prev => ({ ...prev, [key]: value }))
  }

  const handleTest = async (useSaved = false) => {
    if (!sessionId) return
    setIsBusy(true)
    setError(null)
    try {
      const result = useSaved
        ? await testDBConnection(sessionId)
        : await testDBConnection(sessionId, normalizeDraft(form))
      setTestResult(result)
    } catch (err) {
      setTestResult(null)
      setError(err instanceof Error ? err.message : '测试连接失败')
    } finally {
      setIsBusy(false)
    }
  }

  const handleSave = async () => {
    if (!sessionId) return
    setIsBusy(true)
    setError(null)
    try {
      const saved = await setDBConnection(sessionId, normalizeDraft(form))
      setSavedConnection(saved)
      setForm({ ...DEFAULT_FORM, ...saved, password: '' })
      setIsExpanded(false)
      setTestResult({
        success: true,
        latency_ms: testResult?.latency_ms ?? null,
        error: null,
      })
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存连接失败')
    } finally {
      setIsBusy(false)
    }
  }

  const handleRemove = async () => {
    if (!sessionId) return
    setIsBusy(true)
    setError(null)
    try {
      await removeDBConnection(sessionId)
      setSavedConnection(null)
      setForm(DEFAULT_FORM)
      setTestResult(null)
      setIsExpanded(false)
    } catch (err) {
      setError(err instanceof Error ? err.message : '移除连接失败')
    } finally {
      setIsBusy(false)
    }
  }

  return (
    <section
      style={{
        border: '1px solid var(--layer-border)',
        borderRadius: '16px',
        background: 'rgba(255,255,255,0.02)',
        overflow: 'hidden',
      }}
    >
      <button
        onClick={() => setIsExpanded(prev => !prev)}
        disabled={!sessionId}
        style={{
          width: '100%',
          border: 'none',
          background: 'transparent',
          padding: '12px 14px',
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          color: sessionId ? 'var(--text-bright)' : 'var(--text-muted)',
          cursor: sessionId ? 'pointer' : 'default',
          textAlign: 'left',
        }}
      >
        <div
          style={{
            width: '30px',
            height: '30px',
            borderRadius: '12px',
            display: 'grid',
            placeItems: 'center',
            background: 'rgba(255,255,255,0.05)',
          }}
        >
          <Database size={15} />
        </div>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: '13px', fontWeight: 700 }}>数据库连接</div>
          <div
            style={{
              marginTop: '2px',
              fontSize: '11px',
              color: savedConnection ? 'var(--success)' : 'var(--text-muted)',
              whiteSpace: 'nowrap',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
            }}
          >
            {!sessionId
              ? '先选择一个会话'
              : savedConnection
              ? `${savedConnection.name} · ${savedConnection.db_type.toUpperCase()}`
              : '未配置'}
          </div>
        </div>
      </button>

      {isExpanded && sessionId && (
        <div
          style={{
            borderTop: '1px solid var(--layer-border)',
            padding: '12px 14px 14px',
            display: 'flex',
            flexDirection: 'column',
            gap: '12px',
          }}
        >
          {savedConnection ? (
            <>
              <ConnectionSummary connection={savedConnection} />
              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                <ActionButton
                  label="测试"
                  icon={<RefreshCw size={13} />}
                  onClick={() => handleTest(true)}
                  disabled={isBusy}
                />
                <ActionButton
                  label="断开"
                  icon={<Unplug size={13} />}
                  onClick={handleRemove}
                  disabled={isBusy}
                  tone="danger"
                />
              </div>
            </>
          ) : (
            <>
              <FormRow>
                <Field label="名称">
                  <input value={form.name} onChange={e => updateForm('name', e.target.value)} style={inputStyle} />
                </Field>
                <Field label="类型">
                  <select
                    value={form.db_type}
                    onChange={e => updateForm('db_type', e.target.value as DBConnectionDraft['db_type'])}
                    style={inputStyle}
                  >
                    <option value="mysql">MySQL</option>
                    <option value="sqlite">SQLite</option>
                  </select>
                </Field>
              </FormRow>

              <FormRow>
                <Field label={isSQLite ? '文件路径' : '主机'}>
                  <input value={form.host} onChange={e => updateForm('host', e.target.value)} style={inputStyle} />
                </Field>
                {!isSQLite && (
                  <Field label="端口">
                    <input
                      value={form.port ?? 3306}
                      onChange={e => updateForm('port', Number(e.target.value) || 3306)}
                      style={inputStyle}
                    />
                  </Field>
                )}
              </FormRow>

              {!isSQLite && (
                <>
                  <FormRow>
                    <Field label="数据库">
                      <input value={form.database ?? ''} onChange={e => updateForm('database', e.target.value)} style={inputStyle} />
                    </Field>
                    <Field label="用户名">
                      <input value={form.username ?? ''} onChange={e => updateForm('username', e.target.value)} style={inputStyle} />
                    </Field>
                  </FormRow>
                  <Field label="密码">
                    <input
                      type="password"
                      value={form.password ?? ''}
                      onChange={e => updateForm('password', e.target.value)}
                      style={inputStyle}
                    />
                  </Field>
                </>
              )}

              <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                <ActionButton
                  label="测试连接"
                  icon={<ShieldCheck size={13} />}
                  onClick={() => handleTest(false)}
                  disabled={!canSubmit || isBusy}
                />
                <ActionButton
                  label="保存"
                  icon={<PlugZap size={13} />}
                  onClick={handleSave}
                  disabled={!canSubmit || isBusy}
                  tone="primary"
                />
              </div>
            </>
          )}

          {testResult && (
            <div
              style={{
                borderRadius: '12px',
                padding: '10px 12px',
                fontSize: '12px',
                border: '1px solid var(--border)',
                background: testResult.success
                  ? 'rgba(34,197,94,0.08)'
                  : 'rgba(248,113,113,0.08)',
                color: testResult.success ? 'var(--success)' : 'var(--error)',
              }}
            >
              {testResult.success
                ? `连接成功${typeof testResult.latency_ms === 'number' ? `，耗时 ${testResult.latency_ms}ms` : ''}`
                : testResult.error || '连接失败'}
            </div>
          )}

          {error && (
            <div
              style={{
                borderRadius: '12px',
                padding: '10px 12px',
                fontSize: '12px',
                border: '1px solid rgba(248,113,113,0.28)',
                background: 'rgba(248,113,113,0.08)',
                color: 'var(--error)',
                whiteSpace: 'pre-wrap',
              }}
            >
              {error}
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function normalizeDraft(draft: DBConnectionDraft): DBConnectionDraft {
  if (draft.db_type === 'sqlite') {
    return {
      name: draft.name.trim(),
      db_type: 'sqlite',
      host: draft.host.trim(),
      port: null,
      database: draft.database?.trim() || null,
      username: null,
      password: null,
    }
  }

  return {
    name: draft.name.trim(),
    db_type: 'mysql',
    host: draft.host.trim(),
    port: draft.port ?? 3306,
    database: draft.database?.trim() || '',
    username: draft.username?.trim() || '',
    password: draft.password ?? '',
  }
}

function ConnectionSummary({ connection }: { connection: DBConnectionInfo }) {
  return (
    <div
      style={{
        borderRadius: '14px',
        border: '1px solid var(--border)',
        background: 'rgba(255,255,255,0.04)',
        padding: '12px',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px',
      }}
    >
      <div style={{ fontSize: '13px', fontWeight: 700, color: 'var(--text-bright)' }}>
        {connection.name}
      </div>
      <div style={{ fontSize: '12px', color: 'var(--text-muted)', lineHeight: 1.7 }}>
        类型：{connection.db_type.toUpperCase()}
        <br />
        {connection.db_type === 'sqlite'
          ? `路径：${connection.host}`
          : `库：${connection.database} @ ${connection.host}:${connection.port ?? 3306}`}
      </div>
    </div>
  )
}

function Field({
  label,
  children,
}: {
  label: string
  children: ReactNode
}) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: '6px', flex: 1, minWidth: 0 }}>
      <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{label}</span>
      {children}
    </label>
  )
}

function FormRow({ children }: { children: ReactNode }) {
  return (
    <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
      {children}
    </div>
  )
}

function ActionButton({
  label,
  icon,
  onClick,
  disabled,
  tone = 'default',
}: {
  label: string
  icon: ReactNode
  onClick: () => void
  disabled?: boolean
  tone?: 'default' | 'primary' | 'danger'
}) {
  const toneStyle =
    tone === 'primary'
      ? {
          background: 'var(--brand)',
          color: 'white',
          borderColor: 'color-mix(in srgb, var(--brand) 80%, black)',
        }
      : tone === 'danger'
      ? {
          background: 'rgba(248,113,113,0.1)',
          color: 'var(--error)',
          borderColor: 'rgba(248,113,113,0.24)',
        }
      : {
          background: 'rgba(255,255,255,0.04)',
          color: 'var(--text-bright)',
          borderColor: 'var(--border)',
        }

  return (
    <button
      onClick={onClick}
      disabled={disabled}
      style={{
        borderRadius: '10px',
        border: `1px solid ${toneStyle.borderColor}`,
        background: toneStyle.background,
        color: toneStyle.color,
        padding: '8px 12px',
        display: 'inline-flex',
        alignItems: 'center',
        gap: '6px',
        fontSize: '12px',
        cursor: disabled ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.6 : 1,
      }}
    >
      {icon}
      <span>{label}</span>
    </button>
  )
}

const inputStyle: CSSProperties = {
  width: '100%',
  borderRadius: '10px',
  border: '1px solid var(--border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text-bright)',
  padding: '9px 10px',
  fontSize: '12px',
  outline: 'none',
}
