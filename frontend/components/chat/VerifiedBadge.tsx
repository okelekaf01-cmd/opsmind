'use client'

import { useState, type CSSProperties } from 'react'
import type { ToolCallLogEntry } from '@/types'

interface VerifiedBadgeProps {
  verified: boolean
  executionMode?: string
  packId?: string
  toolCallsLog?: ToolCallLogEntry[]
  onShowExplain?: () => void
}

const EXECUTION_MODE_LABEL: Record<string, string> = {
  analysis:  '文件分析',
  sandbox:   '沙箱执行',
  db_query:  '数仓查询',
  rag:       '知识库检索',
  chat:      '对话',
}

export function VerifiedBadge({
  verified,
  executionMode,
  packId,
  toolCallsLog = [],
  onShowExplain,
}: VerifiedBadgeProps) {
  const [open, setOpen] = useState(false)

  const chipStyle: CSSProperties = {
    display:       'inline-flex',
    alignItems:    'center',
    gap:           '4px',
    padding:       '2px 8px',
    borderRadius:  '999px',
    fontSize:      '11px',
    fontWeight:    600,
    cursor:        'pointer',
    border:        '1px solid',
    userSelect:    'none',
    background:    verified ? 'var(--verified-bg, #e6f4ea)'   : 'var(--unverified-bg, #fce8e6)',
    color:         verified ? 'var(--verified-fg, #1e7e34)'   : 'var(--unverified-fg, #c5221f)',
    borderColor:   verified ? 'var(--verified-border, #a8d5b5)' : 'var(--unverified-border, #f5c6c3)',
  }

  const popoverStyle: CSSProperties = {
    position:    'absolute',
    top:         '28px',
    left:        0,
    zIndex:      100,
    background:  'var(--surface-high)',
    border:      '1px solid var(--border)',
    borderRadius:'var(--radius-lg)',
    padding:     '12px 14px',
    width:       'min(260px, calc(100vw - 48px))',
    boxShadow:   'var(--shadow-lg, 0 4px 16px rgba(0,0,0,.12))',
    fontSize:    '12px',
  }

  const artifacts = toolCallsLog.length
  const modeLabel = executionMode ? (EXECUTION_MODE_LABEL[executionMode] ?? executionMode) : '标准执行'

  return (
    <div style={{ position: 'relative', display: 'inline-block' }}>
      <span style={chipStyle} onClick={() => setOpen(v => !v)} title="点击查看执行详情">
        {verified ? '✓ 已验证' : '未验证'}
      </span>

      {open && (
        <>
          {/* 点击外部关闭 */}
          <div
            style={{ position: 'fixed', inset: 0, zIndex: 99 }}
            onClick={() => setOpen(false)}
          />
          <div style={popoverStyle}>
            <div style={{ fontWeight: 600, marginBottom: '8px', color: 'var(--text)' }}>
              执行详情
            </div>
            <Row label="执行方式" value={modeLabel} />
            <Row label="工具调用" value={`${artifacts} 次`} />
            {packId && (
              <Row label="凭证 ID" value={packId.slice(0, 8) + '...'} mono />
            )}
            <Row
              label="状态"
              value={verified ? '✓ 已验证' : '未验证'}
              color={verified ? 'var(--verified-fg, #1e7e34)' : 'var(--unverified-fg, #c5221f)'}
            />
            {onShowExplain && (
              <button
                onClick={() => { setOpen(false); onShowExplain() }}
                style={{
                  marginTop:    '10px',
                  width:        '100%',
                  padding:      '5px 0',
                  border:       '1px solid var(--border)',
                  borderRadius: 'var(--radius)',
                  background:   'var(--surface)',
                  color:        'var(--text-muted)',
                  fontSize:     '12px',
                  cursor:       'pointer',
                }}
              >
                查看执行过程 →
              </button>
            )}
          </div>
        </>
      )}
    </div>
  )
}

function Row({ label, value, mono, color }: {
  label: string; value: string; mono?: boolean; color?: string
}) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between',
                  marginBottom: '4px', gap: '8px' }}>
      <span style={{ color: 'var(--text-muted)' }}>{label}</span>
      <span style={{ fontFamily: mono ? 'monospace' : undefined,
                     color: color ?? 'var(--text)', fontWeight: 500 }}>
        {value}
      </span>
    </div>
  )
}
