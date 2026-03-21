'use client'

/**
 * StreamingMessage — 流式进行中的 assistant 消息
 *
 * 依赖 C 的 ErrorBanner.tsx，该组件 props 接口需更新为：
 *   interface ErrorBannerProps { onRetry: () => void }
 * 当前 C 的实现是 { message, onDismiss? }，存在类型不兼容。
 * TODO: C 更新 ErrorBanner 后移除此注释及下方 @ts-expect-error。
 */

import { ErrorBanner }   from '@/components/ui/ErrorBanner'
import { IntentBadge }   from '@/components/chat/IntentBadge'
import { ToolCallCard }  from '@/components/chat/ToolCallCard'
import { ChartViewer }   from '@/components/visualization/ChartViewer'
import type { ChartItem, TableItem, ToolCall } from '@/types'

export interface StreamingState {
  content:  string
  intent?:  string
  logic?:   string
  domain?:  string
  tools:    ToolCall[]
  charts:   ChartItem[]
  tables:   TableItem[]
  error:    boolean
}

interface StreamingMessageProps extends StreamingState {
  onRetry: () => void
}

export function StreamingMessage({
  content,
  intent,
  logic,
  domain,
  tools,
  charts,
  tables,
  error,
  onRetry,
}: StreamingMessageProps) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '8px', padding: '4px 0' }}>

      {intent && <IntentBadge primary={intent} logic={logic} domain={domain} />}

      {tools.length > 0 && (
        <ToolCallCard
          tools={tools}
          streamDone={false}
          disconnected={error}
        />
      )}

      {/* 流式文本 + 光标 */}
      <div style={{
        fontSize:   '14px',
        lineHeight: '1.7',
        color:      'var(--text)',
        whiteSpace: 'pre-wrap',
        wordBreak:  'break-word',
      }}>
        {content || <span style={{ color: 'var(--text-muted)', fontSize: '13px' }}>正在生成...</span>}
        {!error && (
          <span style={{
            display:       'inline-block',
            width:         '2px',
            height:        '15px',
            background:    'var(--brand)',
            marginLeft:    '1px',
            verticalAlign: 'text-bottom',
            animation:     'cursor-blink 1s step-start infinite',
          }} />
        )}
      </div>

      {charts.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          {charts.map(c => <ChartViewer key={c.filename} filename={c.filename} />)}
        </div>
      )}

      {tables.length > 0 && (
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

      {/* 断线错误提示 — C 需更新 ErrorBanner props 为 { onRetry: () => void } */}
      {error && (
        <ErrorBanner onRetry={onRetry} />
      )}

    </div>
  )
}
