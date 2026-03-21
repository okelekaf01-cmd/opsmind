'use client'

import type { Message } from '@/types'
import { IntentBadge }   from '@/components/chat/IntentBadge'
import { ToolCallCard }  from '@/components/chat/ToolCallCard'
import { ChartViewer }   from '@/components/visualization/ChartViewer'

interface MessageBubbleProps {
  message: Message
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const { role, content, intent, logic, domain, tools, charts, tables, timestamp } = message

  // ── 用户消息 ────────────────────────────────────────────────
  if (role === 'user') {
    return (
      <div style={{ display: 'flex', justifyContent: 'flex-end', padding: '4px 0' }}>
        <div style={{
          maxWidth:     '70%',
          padding:      '10px 14px',
          borderRadius: 'var(--radius-lg)',
          background:   'var(--brand)',
          color:        '#fff',
          fontSize:     '14px',
          lineHeight:   '1.6',
          whiteSpace:   'pre-wrap',
          wordBreak:    'break-word',
        }}>
          {content}
        </div>
      </div>
    )
  }

  // ── 错误消息 ────────────────────────────────────────────────
  if (role === 'error') {
    return (
      <div style={{
        padding:      '10px 14px',
        borderRadius: 'var(--radius)',
        background:   'rgba(248,113,113,0.08)',
        border:       '1px solid var(--error)',
        color:        'var(--error)',
        fontSize:     '14px',
      }}>
        ⚠ {content}
      </div>
    )
  }

  // ── Assistant 消息 ──────────────────────────────────────────
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', padding: '4px 0' }}>

      {intent && (
        <IntentBadge primary={intent} logic={logic} domain={domain} />
      )}

      {tools && tools.length > 0 && (
        <ToolCallCard
          tools={tools}
          streamDone={true}
          disconnected={message.error === true}
        />
      )}

      {content && (
        <div style={{
          fontSize:   '14px',
          lineHeight: '1.7',
          color:      'var(--text)',
          whiteSpace: 'pre-wrap',
          wordBreak:  'break-word',
        }}>
          {content}
        </div>
      )}

      {charts && charts.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {charts.map(c => (
            <ChartViewer key={c.filename} filename={c.filename} />
          ))}
        </div>
      )}

      {tables && tables.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {tables.map(t => (
            <iframe
              key={t.filename}
              src={t.url}
              sandbox="allow-scripts"
              title={`表格：${t.filename}`}
              style={{
                width:        '100%',
                height:       '300px',
                border:       '1px solid var(--border)',
                borderRadius: 'var(--radius-lg)',
                background:   'var(--surface)',
              }}
            />
          ))}
        </div>
      )}

      <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>{timestamp}</span>
    </div>
  )
}
