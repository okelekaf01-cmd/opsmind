'use client'

import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'

// ── 类型定义 ─────────────────────────────────────────────────────────────────

export interface ToolCall {
  name:      string
  status:    'running' | 'done' | 'error'
  errorMsg?: string
}

interface ToolCallCardProps {
  tools:        ToolCall[]
  streamDone:   boolean   // true = 收到 SSE done 事件
  disconnected?: boolean  // true = SSE 断开且未收到 done
}

// ── 工具元信息（写死，本期只有 3 个工具）─────────────────────────────────────

const TOOL_META: Record<string, { label: string; icon: string }> = {
  query_knowledge_base: { label: '查询知识库',   icon: '📚' },
  get_data_info:        { label: '读取数据结构', icon: '🔍' },
  analyze_data:         { label: '分析数据',     icon: '📊' },
}

function getMeta(name: string) {
  return TOOL_META[name] ?? { label: name, icon: '⚙️' }
}

// ── 主组件 ────────────────────────────────────────────────────────────────────

export function ToolCallCard({ tools, streamDone, disconnected = false }: ToolCallCardProps) {
  const hasError   = tools.some(t => t.status === 'error')
  const doneCount  = tools.filter(t => t.status === 'done').length
  const errorCount = tools.filter(t => t.status === 'error').length

  const [isExpanded, setIsExpanded] = useState(true)

  // 全部成功 + done 事件到达 → 800ms 后自动折叠
  useEffect(() => {
    if (streamDone && !hasError && !disconnected) {
      const t = setTimeout(() => setIsExpanded(false), 800)
      return () => clearTimeout(t)
    }
  }, [streamDone, hasError, disconnected])

  if (tools.length === 0) return null

  // 折叠栏摘要文字和颜色
  const summaryText = disconnected
    ? '连接中断，部分步骤未完成'
    : !streamDone
    ? '正在处理...'
    : hasError
    ? `${doneCount} 步完成 · ${errorCount} 步失败`
    : `${doneCount} 步完成`

  const summaryColor = disconnected || hasError
    ? 'var(--error)'
    : streamDone
    ? 'var(--success)'
    : 'var(--text-muted)'

  return (
    <div style={{
      borderRadius: 'var(--radius-lg)',
      border: '1px solid var(--border)',
      background: 'var(--surface)',
      overflow: 'hidden',
      fontSize: '13px',
    }}>

      {/* Header — 始终可见，点击切换展开/折叠 */}
      <button
        onClick={() => setIsExpanded(prev => !prev)}
        style={{
          width: '100%',
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          padding: '10px 14px',
          background: 'none',
          border: 'none',
          cursor: 'pointer',
          color: 'var(--text)',
          textAlign: 'left',
        }}
      >
        <span style={{ fontSize: '15px' }}>⚙️</span>
        <span style={{ flex: 1, color: summaryColor }}>{summaryText}</span>
        <motion.span
          animate={{ rotate: isExpanded ? 0 : 180 }}
          transition={{ duration: 0.2 }}
          style={{ color: 'var(--text-muted)', display: 'inline-block' }}
        >
          ▾
        </motion.span>
      </button>

      {/* 可折叠体 */}
      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            key="body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.22, ease: 'easeInOut' }}
            style={{ overflow: 'hidden' }}
          >
            <div style={{
              padding: '10px 14px 12px',
              borderTop: '1px solid var(--border)',
              display: 'flex',
              flexDirection: 'column',
              gap: '10px',
            }}>
              {tools.map((tool, idx) => (
                <ToolRow key={idx} tool={tool} />
              ))}

              {disconnected && (
                <div style={{
                  color: 'var(--error)',
                  fontSize: '12px',
                  padding: '6px 8px',
                  background: 'rgba(248, 113, 113, 0.08)',
                  borderRadius: 'var(--radius)',
                }}>
                  ⚠ SSE 连接已断开，以上未完成步骤状态不可靠
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

    </div>
  )
}

// ── 单行工具记录 ──────────────────────────────────────────────────────────────

function ToolRow({ tool }: { tool: ToolCall }) {
  const meta = getMeta(tool.name)

  const statusNode = {
    running: <Spinner />,
    done:    <span style={{ color: 'var(--success)' }}>✓</span>,
    error:   <span style={{ color: 'var(--error)' }}>✗</span>,
  }[tool.status]

  const statusLabel = {
    running: '进行中...',
    done:    '完成',
    error:   '失败',
  }[tool.status]

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <span>{meta.icon}</span>
        <span style={{ flex: 1, color: 'var(--text)' }}>{meta.label}</span>
        <span style={{
          fontSize: '12px',
          color: tool.status === 'error' ? 'var(--error)' : 'var(--text-muted)',
        }}>
          {statusLabel}
        </span>
        <span style={{ width: '18px', textAlign: 'center', lineHeight: 1 }}>
          {statusNode}
        </span>
      </div>

      {/* 错误详情展开 */}
      {tool.status === 'error' && tool.errorMsg && (
        <div style={{
          marginTop: '5px',
          marginLeft: '26px',
          padding: '5px 8px',
          background: 'rgba(248, 113, 113, 0.08)',
          borderRadius: 'var(--radius)',
          color: 'var(--error)',
          fontSize: '12px',
          lineHeight: 1.5,
        }}>
          {tool.errorMsg}
        </div>
      )}
    </div>
  )
}

// ── 旋转 loading 图标 ─────────────────────────────────────────────────────────

function Spinner() {
  return (
    <motion.span
      animate={{ rotate: 360 }}
      transition={{ duration: 1, repeat: Infinity, ease: 'linear' }}
      style={{ display: 'inline-block', color: 'var(--brand)', lineHeight: 1 }}
    >
      ↻
    </motion.span>
  )
}
