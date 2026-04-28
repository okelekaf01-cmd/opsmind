'use client'

import * as React from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import type { AgentTraceEntry } from '@/types'

interface AgentTraceCardProps {
  traces: AgentTraceEntry[]
  streamDone: boolean
}

function getToneColor(level?: AgentTraceEntry['level']) {
  if (level === 'error') return 'var(--error)'
  if (level === 'warning') return 'var(--warning)'
  return 'var(--text-muted)'
}

// 周期 4 — AgentPhase 颜色映射（与后端 src/utils/agent_phases.py 的 StrEnum 值对齐）
const PHASE_BG: Record<string, string> = {
  // 周期 4 阶段化协调相关
  kb_retrieve:       'color-mix(in srgb, var(--brand) 14%, transparent)',
  relation_discover: 'color-mix(in srgb, var(--brand) 14%, transparent)',
  sql_generate:      'color-mix(in srgb, #8b5cf6 14%, transparent)',
  sql_execute:       'color-mix(in srgb, #8b5cf6 14%, transparent)',
  repair:            'rgba(251,191,36,0.16)',
  validate:          'rgba(56,189,248,0.16)',
  output:            'color-mix(in srgb, var(--brand) 14%, transparent)',
  // 既有 phase
  agent_loop:        'var(--surface-high)',
  tool_dispatch:     'var(--surface-high)',
  tool_result:       'var(--surface-high)',
  guardrail:         'rgba(248,113,113,0.14)',
  finalize:          'var(--surface-high)',
  direct_analysis:   'var(--surface-high)',
  sandbox_exec:      'color-mix(in srgb, #8b5cf6 14%, transparent)',
  plan_analysis:     'var(--surface-high)',
  execute_analysis:  'var(--surface-high)',
}

const PHASE_COLOR: Record<string, string> = {
  repair:    '#b45309',
  validate:  '#0369a1',
  guardrail: 'var(--error)',
}

function phaseStyle(phase?: string): React.CSSProperties {
  const bg = phase && PHASE_BG[phase] ? PHASE_BG[phase] : 'var(--surface-high)'
  const color = phase && PHASE_COLOR[phase] ? PHASE_COLOR[phase] : 'var(--text-subtle)'
  return {
    display: 'inline-block',
    padding: '0 6px',
    borderRadius: '999px',
    background: bg,
    color,
    fontWeight: 600,
    fontSize: '10px',
  }
}

export function AgentTraceCard({ traces, streamDone }: AgentTraceCardProps) {
  const safeTraces = traces.filter(trace => trace?.message?.trim())
  const [latest] = safeTraces.slice(-1)
  const defaultExpanded = false
  const hasWarnings = safeTraces.some(trace => trace.level === 'warning' || trace.level === 'error')

  if (safeTraces.length === 0) return null

  return (
    <TraceDisclosure
      title={streamDone ? '执行日志' : '执行中日志'}
      subtitle={latest?.message ?? '正在执行中...'}
      tone={hasWarnings ? 'warning' : 'default'}
      defaultExpanded={defaultExpanded}
      count={safeTraces.length}
    >
      {safeTraces.map((trace, index) => (
        <div
          key={`${trace.timestamp ?? 'trace'}:${index}`}
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            gap: '10px',
            padding: '8px 0',
            borderTop: index === 0 ? 'none' : '1px solid var(--layer-border)',
          }}
        >
          <span
            style={{
              width: '8px',
              height: '8px',
              marginTop: '6px',
              borderRadius: '999px',
              flexShrink: 0,
              background: getToneColor(trace.level),
            }}
          />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div
              style={{
                color: 'var(--text)',
                fontSize: '13px',
                lineHeight: 1.6,
              }}
            >
              {trace.message}
            </div>
            {(trace.phase || trace.timestamp) && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '8px',
                  marginTop: '4px',
                  color: 'var(--text-subtle)',
                  fontSize: '11px',
                }}
              >
                {trace.phase && <span style={phaseStyle(trace.phase)}>{trace.phase}</span>}
                {trace.timestamp && <span>{trace.timestamp}</span>}
              </div>
            )}
          </div>
        </div>
      ))}
    </TraceDisclosure>
  )
}

function TraceDisclosure({
  title,
  subtitle,
  tone,
  defaultExpanded,
  count,
  children,
}: {
  title: string
  subtitle: string
  tone: 'default' | 'warning'
  defaultExpanded: boolean
  count: number
  children: React.ReactNode
}) {
  const [expanded, setExpanded] = React.useState(defaultExpanded)

  React.useEffect(() => {
    if (!defaultExpanded) return
    setExpanded(true)
  }, [defaultExpanded, count])

  const summaryColor = tone === 'warning' ? 'var(--warning)' : 'var(--text-subtle)'

  return (
    <div
      style={{
        borderRadius: 'var(--radius-lg)',
        background: 'var(--card-bg)',
        border: '1px solid var(--card-border)',
        overflow: 'hidden',
        fontSize: '13px',
      }}
    >
      <button
        onClick={() => setExpanded(prev => !prev)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
          padding: '10px 14px',
          border: 'none',
          background: 'none',
          textAlign: 'left',
          cursor: 'pointer',
        }}
      >
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ color: 'var(--text)', fontSize: '12px', fontWeight: 700 }}>{title}</div>
          <div
            style={{
              color: summaryColor,
              fontSize: '12px',
              marginTop: '2px',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {subtitle}
          </div>
        </div>
        <span
          style={{
            color: 'var(--text-subtle)',
            fontSize: '11px',
            whiteSpace: 'nowrap',
          }}
        >
          {count} 条
        </span>
        <motion.span
          animate={{ rotate: expanded ? 0 : 180 }}
          transition={{ duration: 0.18 }}
          style={{ color: 'var(--text-subtle)', display: 'inline-block', fontSize: '11px' }}
        >
          ▾
        </motion.span>
      </button>

      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            style={{ overflow: 'hidden' }}
          >
            <div
              style={{
                padding: '0 14px 10px',
                borderTop: '1px solid var(--layer-border)',
              }}
            >
              {children}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
