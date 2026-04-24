'use client'

import { useState, type CSSProperties } from 'react'
import type { ToolCallLogEntry } from '@/types'

interface ExplainPanelProps {
  toolCallsLog: ToolCallLogEntry[]
  executionMode?: string
  verified?: boolean
}

const STATUS_COLOR: Record<string, string> = {
  success: 'var(--verified-fg, #1e7e34)',
  error:   'var(--unverified-fg, #c5221f)',
  skipped: 'var(--text-muted)',
}

const STATUS_ICON: Record<string, string> = {
  success: '✓',
  error:   '✗',
  skipped: '–',
}

const TOOL_LABEL: Record<string, string> = {
  get_data_info:            '读取数据结构',
  plan_analysis:            '制定分析计划',
  execute_analysis:         '渲染图表 & 生成洞察',
  run_code:                 '沙箱执行代码',
  query_knowledge_base:     '查询知识库',
  export_to_excel:          '导出 Excel',
  db_list_tables:           '列举数据库表',
  db_describe_table:        '查看表结构',
  db_sample_table:          '采样表数据',
  db_execute_sql:           '执行 SQL 查询',
}

export function ExplainPanel({ toolCallsLog, executionMode, verified }: ExplainPanelProps) {
  const [open, setOpen] = useState(false)

  if (!toolCallsLog || toolCallsLog.length === 0) return null

  const totalMs = toolCallsLog.reduce((s, e) => s + (e.duration_ms || 0), 0)
  const hasError = toolCallsLog.some(e => e.status === 'error')

  const toggleStyle: CSSProperties = {
    display:    'inline-flex',
    alignItems: 'center',
    gap:        '4px',
    fontSize:   '12px',
    color:      'var(--text-muted)',
    cursor:     'pointer',
    background: 'none',
    border:     'none',
    padding:    '2px 0',
    userSelect: 'none',
  }

  return (
    <div style={{ marginTop: '8px' }}>
      <button style={toggleStyle} onClick={() => setOpen(v => !v)}>
        <span style={{ fontSize: '10px' }}>{open ? '▾' : '▸'}</span>
        执行过程
        <span style={{ color: hasError ? 'var(--unverified-fg,#c5221f)' : 'var(--text-muted)' }}>
          · {toolCallsLog.length} 步 · {_fmtMs(totalMs)}
        </span>
      </button>

      {open && (
        <div style={{
          marginTop:    '6px',
          border:       '1px solid var(--border)',
          borderRadius: 'var(--radius-lg)',
          overflow:     'hidden',
          fontSize:     '12px',
        }}>
          {/* 头部摘要 */}
          <div style={{
            padding:    '8px 12px',
            background: 'var(--surface-high)',
            borderBottom: '1px solid var(--border)',
            display:    'flex',
            gap:        '16px',
            flexWrap:   'wrap',
          }}>
            <span style={{ color: 'var(--text-muted)' }}>
              模式：<b style={{ color: 'var(--text)' }}>{executionMode ?? '—'}</b>
            </span>
            <span style={{ color: 'var(--text-muted)' }}>
              耗时：<b style={{ color: 'var(--text)' }}>{_fmtMs(totalMs)}</b>
            </span>
            <span style={{ color: 'var(--text-muted)' }}>
              结果：<b style={{ color: verified ? 'var(--verified-fg,#1e7e34)' : 'var(--unverified-fg,#c5221f)' }}>
                {verified ? 'Verified ✓' : 'Unverified ✗'}
              </b>
            </span>
          </div>

          {/* 时间线 */}
          {toolCallsLog.map((entry, i) => (
            <div key={i} style={{
              display:      'flex',
              alignItems:   'flex-start',
              gap:          '10px',
              padding:      '7px 12px',
              borderBottom: i < toolCallsLog.length - 1 ? '1px solid var(--border)' : 'none',
              background:   entry.status === 'error' ? 'var(--error-bg, #fff5f5)' : 'transparent',
            }}>
              {/* 序号 + 状态 */}
              <div style={{ minWidth: '28px', textAlign: 'center' }}>
                <span style={{ color: 'var(--text-muted)', marginRight: '2px' }}>{i + 1}.</span>
                <span style={{ color: STATUS_COLOR[entry.status] ?? 'var(--text-muted)', fontWeight: 700 }}>
                  {STATUS_ICON[entry.status] ?? '?'}
                </span>
              </div>

              {/* 工具名 + 参数摘要 */}
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600, color: 'var(--text)' }}>
                  {TOOL_LABEL[entry.tool_name] ?? entry.tool_name}
                </div>
                {entry.args_summary && (
                  <div style={{ color: 'var(--text-muted)', marginTop: '1px',
                                whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {entry.args_summary}
                  </div>
                )}
                {entry.error && (
                  <div style={{ color: 'var(--unverified-fg,#c5221f)', marginTop: '2px' }}>
                    {entry.error}
                  </div>
                )}
              </div>

              {/* 耗时 */}
              <div style={{ color: 'var(--text-muted)', whiteSpace: 'nowrap', fontSize: '11px' }}>
                {_fmtMs(entry.duration_ms)}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function _fmtMs(ms: number): string {
  if (!ms) return '—'
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(1)}s`
}
