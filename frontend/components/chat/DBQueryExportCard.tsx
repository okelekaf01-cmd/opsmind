'use client'

import { useState } from 'react'
import { AlertTriangle, ChevronRight, Database, Download, FileSpreadsheet } from 'lucide-react'
import { resolveApiUrl } from '@/lib/api'
import { cn } from '@/lib/utils'
import type { DBQueryExport } from '@/types'

interface DBQueryExportCardProps {
  data: DBQueryExport
}

function formatNumber(n: number | undefined): string {
  if (typeof n !== 'number' || !Number.isFinite(n)) return '-'
  return n.toLocaleString()
}

function riskTone(level?: string): { label: string; color: string; bg: string } {
  switch ((level ?? '').toLowerCase()) {
    case 'high':
      return { label: 'HIGH', color: 'var(--error)', bg: 'rgba(248,113,113,0.12)' }
    case 'medium':
      return { label: 'MEDIUM', color: '#d97706', bg: 'rgba(251,191,36,0.14)' }
    case 'low':
      return { label: 'LOW', color: 'var(--brand)', bg: 'color-mix(in srgb, var(--brand) 10%, transparent)' }
    default:
      return { label: (level || '').toUpperCase(), color: 'var(--text-muted)', bg: 'var(--surface-high)' }
  }
}

function severityTone(sev?: string): { color: string; bg: string; border: string } {
  switch ((sev ?? '').toLowerCase()) {
    case 'error':
      return {
        color: 'var(--error)',
        bg: 'rgba(248,113,113,0.10)',
        border: 'rgba(248,113,113,0.28)',
      }
    case 'warn':
      return {
        color: '#b45309',
        bg: 'rgba(251,191,36,0.10)',
        border: 'rgba(251,191,36,0.30)',
      }
    case 'info':
    default:
      return {
        color: 'var(--text)',
        bg: 'var(--surface-high)',
        border: 'var(--border)',
      }
  }
}

export function DBQueryExportCard({ data }: DBQueryExportCardProps) {
  const [showSql, setShowSql] = useState(false)
  const [showRepair, setShowRepair] = useState(false)
  const [showLineage, setShowLineage] = useState(false)
  const {
    mode,
    filename,
    file_path,
    total_rows,
    columns = [],
    preview_rows = [],
    truncated,
    elapsed_ms,
    sql,
    risk_level,
    warnings = [],
    message,
    auto_repaired,
    auto_repair_category,
    repair_history = [],
    sanity_issues = [],
    sql_lineage,
  } = data

  const tone = riskTone(risk_level)
  const downloadUrl = filename
    ? resolveApiUrl(`/api/charts/${filename}`)
    : null

  return (
    <div
      style={{
        border: '1px solid var(--border)',
        borderRadius: 'var(--radius)',
        background: 'var(--surface)',
        padding: '12px 14px',
        display: 'flex',
        flexDirection: 'column',
        gap: '10px',
        fontSize: '13px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
        <Database size={15} style={{ color: 'var(--brand)' }} />
        <span style={{ fontWeight: 700, color: 'var(--text-bright)' }}>
          DB 查询结果
        </span>
        {mode && (
          <span
            style={{
              fontSize: '11px',
              padding: '1px 8px',
              borderRadius: '999px',
              border: '1px solid var(--border)',
              color: 'var(--text-muted)',
            }}
          >
            {mode}
          </span>
        )}
        {risk_level && (
          <span
            style={{
              fontSize: '11px',
              padding: '1px 8px',
              borderRadius: '999px',
              background: tone.bg,
              color: tone.color,
              fontWeight: 600,
            }}
          >
            风险 {tone.label}
          </span>
        )}
        {typeof elapsed_ms === 'number' && (
          <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
            {elapsed_ms} ms
          </span>
        )}
        {auto_repaired && (
          <span
            title={
              auto_repair_category
                ? `自修复分类：${auto_repair_category}`
                : '自修复已应用'
            }
            style={{
              fontSize: '11px',
              padding: '1px 8px',
              borderRadius: '999px',
              background: 'color-mix(in srgb, var(--brand) 12%, transparent)',
              color: 'var(--brand)',
              fontWeight: 600,
              border: '1px solid color-mix(in srgb, var(--brand) 30%, transparent)',
            }}
          >
            已自修复{auto_repair_category ? ` · ${auto_repair_category}` : ''}
          </span>
        )}
      </div>

      {message && (
        <div style={{ color: 'var(--text)', lineHeight: 1.6 }}>{message}</div>
      )}

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
          gap: '8px',
          fontSize: '12px',
          color: 'var(--text-muted)',
        }}
      >
        <div>
          <div>总行数</div>
          <div style={{ color: 'var(--text-bright)', fontWeight: 600 }}>
            {formatNumber(total_rows)} {truncated && <span style={{ color: '#d97706' }}>（已截断）</span>}
          </div>
        </div>
        <div>
          <div>列数</div>
          <div style={{ color: 'var(--text-bright)', fontWeight: 600 }}>
            {columns.length || '-'}
          </div>
        </div>
        {filename && (
          <div style={{ minWidth: 0 }}>
            <div>导出文件</div>
            <div
              style={{
                color: 'var(--text-bright)',
                fontWeight: 600,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={file_path ?? filename}
            >
              {filename}
            </div>
          </div>
        )}
      </div>

      {warnings.length > 0 && (
        <div
          style={{
            display: 'flex',
            gap: '8px',
            alignItems: 'flex-start',
            padding: '8px 10px',
            borderRadius: 'var(--radius)',
            background: 'rgba(251,191,36,0.08)',
            border: '1px solid rgba(251,191,36,0.25)',
            color: '#b45309',
            fontSize: '12px',
            lineHeight: 1.55,
          }}
        >
          <AlertTriangle size={14} style={{ marginTop: '2px', flexShrink: 0 }} />
          <ul style={{ margin: 0, paddingLeft: '16px' }}>
            {warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      {sanity_issues.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
          {sanity_issues.map((issue, i) => {
            const tone = severityTone(issue.severity)
            return (
              <div
                key={i}
                style={{
                  padding: '7px 10px',
                  borderRadius: 'var(--radius)',
                  background: tone.bg,
                  border: `1px solid ${tone.border}`,
                  color: tone.color,
                  fontSize: '12px',
                  lineHeight: 1.55,
                }}
              >
                <div style={{ fontWeight: 600 }}>
                  [{(issue.severity || 'info').toUpperCase()}] {issue.kind}
                </div>
                <div style={{ marginTop: '2px' }}>{issue.description}</div>
                {issue.suggested_action && (
                  <div style={{ marginTop: '2px', opacity: 0.85 }}>
                    建议：{issue.suggested_action}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {repair_history.length > 0 && (
        <div>
          <button
            onClick={() => setShowRepair(p => !p)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              background: 'transparent',
              border: 'none',
              color: 'var(--text-muted)',
              cursor: 'pointer',
              fontSize: '12px',
              padding: 0,
            }}
          >
            <ChevronRight
              size={12}
              className={cn('transition-transform', showRepair && 'rotate-90')}
            />
            修复轨迹（{repair_history.length} 步）
          </button>
          {showRepair && (
            <ol
              style={{
                marginTop: '6px',
                marginLeft: 0,
                paddingLeft: '20px',
                fontSize: '12px',
                color: 'var(--text)',
                lineHeight: 1.55,
                display: 'flex',
                flexDirection: 'column',
                gap: '6px',
              }}
            >
              {repair_history.map((step, i) => (
                <li key={i}>
                  <span
                    style={{
                      display: 'inline-block',
                      padding: '0 6px',
                      borderRadius: '999px',
                      fontSize: '11px',
                      fontWeight: 600,
                      marginRight: '6px',
                      background: step.success
                        ? 'color-mix(in srgb, var(--brand) 12%, transparent)'
                        : 'rgba(248,113,113,0.10)',
                      color: step.success ? 'var(--brand)' : 'var(--error)',
                    }}
                  >
                    {step.stage}
                  </span>
                  {step.reason ?? (step.success ? '成功' : '失败')}
                  {typeof step.elapsed_ms === 'number' && step.elapsed_ms > 0 && (
                    <span style={{ marginLeft: '8px', color: 'var(--text-muted)' }}>
                      {step.elapsed_ms} ms
                    </span>
                  )}
                  {step.after_sql && step.after_sql !== step.before_sql && (
                    <pre
                      style={{
                        marginTop: '4px',
                        padding: '6px 10px',
                        borderRadius: 'var(--radius)',
                        background: 'var(--surface-high)',
                        border: '1px solid var(--border)',
                        fontSize: '11px',
                        whiteSpace: 'pre-wrap',
                        wordBreak: 'break-word',
                        color: 'var(--text-bright)',
                      }}
                    >
                      <code>{step.after_sql}</code>
                    </pre>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>
      )}

      {sql_lineage && (sql_lineage.referenced_tables?.length || sql_lineage.join_path) && (
        <div>
          <button
            onClick={() => setShowLineage(p => !p)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              background: 'transparent',
              border: 'none',
              color: 'var(--text-muted)',
              cursor: 'pointer',
              fontSize: '12px',
              padding: 0,
            }}
          >
            <ChevronRight
              size={12}
              className={cn('transition-transform', showLineage && 'rotate-90')}
            />
            数据血缘
          </button>
          {showLineage && (
            <div
              style={{
                marginTop: '6px',
                padding: '8px 10px',
                borderRadius: 'var(--radius)',
                background: 'var(--surface-high)',
                border: '1px solid var(--border)',
                fontSize: '12px',
                color: 'var(--text)',
                lineHeight: 1.55,
              }}
            >
              {sql_lineage.referenced_tables && sql_lineage.referenced_tables.length > 0 && (
                <div>
                  <span style={{ color: 'var(--text-muted)' }}>涉及表：</span>
                  {sql_lineage.referenced_tables.map((t, i) => (
                    <span
                      key={i}
                      style={{
                        display: 'inline-block',
                        padding: '1px 8px',
                        borderRadius: '999px',
                        background: 'color-mix(in srgb, var(--brand) 8%, transparent)',
                        color: 'var(--brand)',
                        fontFamily: 'monospace',
                        fontSize: '11px',
                        margin: '0 4px 4px 0',
                      }}
                    >
                      {t}
                    </span>
                  ))}
                </div>
              )}
              {sql_lineage.join_path && (
                <details style={{ marginTop: '6px' }}>
                  <summary style={{ cursor: 'pointer', color: 'var(--text-muted)' }}>
                    JOIN 路径详情
                  </summary>
                  <pre
                    style={{
                      marginTop: '4px',
                      padding: '6px 8px',
                      borderRadius: 'var(--radius)',
                      background: 'var(--surface)',
                      border: '1px solid var(--border)',
                      fontSize: '11px',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                      color: 'var(--text-bright)',
                    }}
                  >
                    <code>{JSON.stringify(sql_lineage.join_path, null, 2)}</code>
                  </pre>
                </details>
              )}
              {sql_lineage.execution_mode && (
                <div style={{ marginTop: '4px', color: 'var(--text-muted)', fontSize: '11px' }}>
                  执行模式：{sql_lineage.execution_mode}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {sql && (
        <div>
          <button
            onClick={() => setShowSql(p => !p)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '4px',
              background: 'transparent',
              border: 'none',
              color: 'var(--text-muted)',
              cursor: 'pointer',
              fontSize: '12px',
              padding: 0,
            }}
          >
            <ChevronRight
              size={12}
              className={cn('transition-transform', showSql && 'rotate-90')}
            />
            查看 SQL
          </button>
          {showSql && (
            <pre
              style={{
                marginTop: '6px',
                padding: '10px 12px',
                borderRadius: 'var(--radius)',
                background: 'var(--surface-high)',
                border: '1px solid var(--border)',
                color: 'var(--text)',
                fontSize: '12px',
                lineHeight: 1.55,
                overflowX: 'auto',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              <code>{sql}</code>
            </pre>
          )}
        </div>
      )}

      {preview_rows.length > 0 && columns.length > 0 && (
        <div
          style={{
            border: '1px solid var(--border)',
            borderRadius: 'var(--radius)',
            overflow: 'auto',
            maxHeight: '260px',
          }}
        >
          <table
            style={{
              width: '100%',
              borderCollapse: 'collapse',
              fontSize: '12px',
            }}
          >
            <thead>
              <tr style={{ background: 'var(--surface-high)' }}>
                {columns.map(c => (
                  <th
                    key={c}
                    style={{
                      padding: '7px 10px',
                      textAlign: 'left',
                      fontWeight: 700,
                      color: 'var(--text-bright)',
                      borderBottom: '1px solid var(--border)',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {preview_rows.map((row, i) => (
                <tr key={i}>
                  {columns.map(c => {
                    const v = row[c]
                    const text =
                      v === null || v === undefined
                        ? ''
                        : typeof v === 'object'
                        ? JSON.stringify(v)
                        : String(v)
                    return (
                      <td
                        key={c}
                        style={{
                          padding: '6px 10px',
                          borderBottom: '1px solid var(--layer-border)',
                          color: 'var(--text)',
                          whiteSpace: 'nowrap',
                          maxWidth: '240px',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                        }}
                        title={text}
                      >
                        {text}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {downloadUrl && (
        <a
          href={downloadUrl}
          download={filename ?? undefined}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            padding: '6px 12px',
            borderRadius: 'var(--radius)',
            border: '1px solid var(--border)',
            background: 'var(--surface-high)',
            color: 'var(--text)',
            fontSize: '12px',
            textDecoration: 'none',
            width: 'fit-content',
          }}
        >
          {filename?.endsWith('.parquet') ? (
            <FileSpreadsheet size={13} />
          ) : (
            <Download size={13} />
          )}
          下载结果文件
        </a>
      )}
    </div>
  )
}
