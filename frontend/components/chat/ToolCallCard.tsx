'use client'

import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import type { ToolCall } from '@/types'

interface ToolCallCardProps {
  tools:         ToolCall[]
  streamDone:    boolean
  disconnected?: boolean
}

const TOOL_META: Record<string, { label: string }> = {
  query_knowledge_base: { label: '查询知识库'   },
  preprocess_data:      { label: '检查并整理数据格式' },
  get_data_info:        { label: '读取数据结构' },
  analyze_data:         { label: '分析数据'     },
  plan_analysis:        { label: '规划分析步骤' },
  execute_analysis:     { label: '执行分析与生成图表' },
}

function getMeta(name: string) {
  return TOOL_META[name] ?? { label: name }
}

export function ToolCallCard({ tools, streamDone, disconnected = false }: ToolCallCardProps) {
  const hasError   = tools.some(t => t.status === 'error')
  const doneCount  = tools.filter(t => t.status === 'done').length
  const errorCount = tools.filter(t => t.status === 'error').length

  const [isExpanded, setIsExpanded] = useState(true)

  useEffect(() => {
    if (streamDone && !hasError && !disconnected) {
      const t = setTimeout(() => setIsExpanded(false), 800)
      return () => clearTimeout(t)
    }
  }, [streamDone, hasError, disconnected])

  if (tools.length === 0) return null

  const summaryText = disconnected
    ? '连接中断'
    : !streamDone
    ? '处理中…'
    : hasError
    ? `${doneCount} 步完成 · ${errorCount} 步失败`
    : `${doneCount} 步完成`

  const summaryColor = disconnected || hasError
    ? 'var(--error)'
    : streamDone
    ? 'var(--success)'
    : 'var(--text-subtle)'

  return (
    <div style={{
      borderRadius: 'var(--radius-lg)',
      background:   'var(--card-bg)',
      border:       '1px solid var(--card-border)',
      overflow:     'hidden',
      fontSize:     '13px',
    }}>
      <button
        onClick={() => setIsExpanded(prev => !prev)}
        style={{
          width:      '100%',
          display:    'flex',
          alignItems: 'center',
          gap:        '8px',
          padding:    '9px 14px',
          background: 'none',
          border:     'none',
          cursor:     'pointer',
          color:      'var(--text)',
          textAlign:  'left',
        }}
      >
        <span style={{ color: summaryColor, flex: 1, fontSize: '12px' }}>{summaryText}</span>
        <motion.span
          animate={{ rotate: isExpanded ? 0 : 180 }}
          transition={{ duration: 0.18 }}
          style={{ color: 'var(--text-subtle)', display: 'inline-block', fontSize: '11px' }}
        >
          ▾
        </motion.span>
      </button>

      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            style={{ overflow: 'hidden' }}
          >
            <div style={{
              padding:       '8px 14px 12px',
              borderTop:     '1px solid var(--layer-border)',
              display:       'flex',
              flexDirection: 'column',
              gap:           '8px',
            }}>
              {tools.map((tool, idx) => (
                <ToolRow key={idx} tool={tool} />
              ))}

              {disconnected && (
                <div style={{
                  color:        'var(--error)',
                  fontSize:     '12px',
                  padding:      '5px 8px',
                  background:   'rgba(248,113,113,0.06)',
                  borderRadius: 'var(--radius)',
                }}>
                  SSE 连接已断开，以上未完成步骤状态不可靠
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}

function ToolRow({ tool }: { tool: ToolCall }) {
  const meta = getMeta(tool.name)

  const statusEl = {
    running: <Spinner />,
    done:    <span style={{ color: 'var(--success)', fontSize: '12px' }}>✓</span>,
    error:   <span style={{ color: 'var(--error)',   fontSize: '12px' }}>✗</span>,
  }[tool.status]

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <span style={{ flex: 1, color: 'var(--text-muted)', fontSize: '12px' }}>{meta.label}</span>
        <span style={{ width: '16px', textAlign: 'center', lineHeight: 1 }}>{statusEl}</span>
      </div>

      {tool.status === 'error' && tool.errorMsg && (
        <div style={{
          marginTop:    '4px',
          marginLeft:   '0',
          padding:      '4px 8px',
          background:   'rgba(248,113,113,0.06)',
          borderRadius: 'var(--radius)',
          color:        'var(--error)',
          fontSize:     '11px',
          lineHeight:   1.5,
        }}>
          {tool.errorMsg}
        </div>
      )}
    </div>
  )
}

function Spinner() {
  return (
    <motion.span
      animate={{ rotate: 360 }}
      transition={{ duration: 1.2, repeat: Infinity, ease: 'linear' }}
      style={{ display: 'inline-block', color: 'var(--text-subtle)', lineHeight: 1, fontSize: '13px' }}
    >
      ↻
    </motion.span>
  )
}
