'use client'

import { useState } from 'react'
import type { Message } from '@/types'
import { AgentTraceCard }   from '@/components/chat/AgentTraceCard'
import { AssistantResponseBlocks } from '@/components/chat/AssistantResponseBlocks'
import { DBQueryExportCard } from '@/components/chat/DBQueryExportCard'
import { ExplainPanel }    from '@/components/chat/ExplainPanel'
import { IntentBadge }     from '@/components/chat/IntentBadge'
import { PreprocessingAdvisorCard } from '@/components/chat/PreprocessingAdvisorCard'
import { ToolCallCard }    from '@/components/chat/ToolCallCard'
import { VerifiedBadge }   from '@/components/chat/VerifiedBadge'
import { ChartViewer }     from '@/components/visualization/ChartViewer'
import { TableViewer }     from '@/components/visualization/TableViewer'
import { MarkdownContent } from '@/components/chat/MarkdownContent'
import { extractResponseBlocks } from '@/lib/responseBlocks'
import { resolveApiUrl } from '@/lib/api'

interface MessageBubbleProps {
  message: Message
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const [showExplain, setShowExplain] = useState(false)
  const {
    role,
    content,
    intent,
    logic,
    domain,
    tools,
    agentTrace,
    charts,
    tables,
    preprocessingIssues,
    dbQueryExport,
    timestamp,
    verified,
    packId,
    executionMode,
    toolCallsLog,
  } = message
  const responseBlocks = extractResponseBlocks(message)
  const renderBlocks = responseBlocks.length > 0

  // ── 用户消息 ────────────────────────────────────────────────
  if (role === 'user') {
    return (
      <div style={{ display: 'flex', justifyContent: 'flex-end', padding: '2px 0' }}>
        <div style={{
          maxWidth:     '72%',
          padding:      '11px 18px',
          borderRadius: 'var(--radius-xl)',
          background:   'var(--user-bubble)',
          border:       '1px solid var(--user-bubble-border)',
          boxShadow:    'var(--shadow-user)',
          color:        'var(--text-bright)',
          fontSize:     '16px',
          lineHeight:   '1.65',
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
        background:   'rgba(248,113,113,0.06)',
        border:       '1px solid rgba(248,113,113,0.2)',
        color:        'var(--error)',
        fontSize:     '14px',
      }}>
        {content}
      </div>
    )
  }

  // ── Assistant 消息 ──────────────────────────────────────────
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', padding: '2px 0' }}>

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

      {agentTrace && agentTrace.length > 0 && (
        <AgentTraceCard traces={agentTrace} streamDone={true} />
      )}

      {preprocessingIssues && (
        <PreprocessingAdvisorCard
          issues={preprocessingIssues}
          sessionId={message.session_id}
        />
      )}

      {dbQueryExport && <DBQueryExportCard data={dbQueryExport} />}

      {renderBlocks ? (
        <AssistantResponseBlocks
          blocks={responseBlocks}
          charts={charts}
          tables={tables}
        />
      ) : (
        <>
          {content && (
            <div style={{ fontSize: '16px' }}>
              <MarkdownContent content={content} />
            </div>
          )}

          {charts && charts.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              {charts.map(c => c.type === 'png' ? (
                <a
                  key={c.filename}
                  href={resolveApiUrl(c.download_url ?? c.url)}
                  download={c.download_filename ?? c.filename}
                  style={{
                    display:        'inline-flex',
                    alignItems:     'center',
                    gap:            '6px',
                    padding:        '7px 14px',
                    borderRadius:   'var(--radius)',
                    border:         '1px solid var(--border)',
                    background:     'var(--surface)',
                    color:          'var(--text-muted)',
                    fontSize:       '13px',
                    textDecoration: 'none',
                    width:          'fit-content',
                  }}
                >
                  ↓ 下载静态图（{c.chart_type ?? 'PNG'}）
                </a>
              ) : (
                <ChartViewer key={c.filename} chart={c} />
              ))}
            </div>
          )}

          {tables && tables.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              {tables.map(t => (
                <TableViewer key={t.filename} table={t} />
              ))}
            </div>
          )}
        </>
      )}

      {/* Verified Badge + Explain Panel */}
      {verified !== undefined && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          <div>
            <VerifiedBadge
              verified={verified}
              executionMode={executionMode}
              packId={packId}
              toolCallsLog={toolCallsLog}
              onShowExplain={toolCallsLog?.length ? () => setShowExplain(v => !v) : undefined}
            />
          </div>
          {(showExplain || toolCallsLog?.some(e => e.status === 'error')) && toolCallsLog?.length && (
            <ExplainPanel
              toolCallsLog={toolCallsLog}
              executionMode={executionMode}
              verified={verified}
            />
          )}
        </div>
      )}

      <span style={{ fontSize: '11px', color: 'var(--text-subtle)' }}>{timestamp}</span>
    </div>
  )
}
