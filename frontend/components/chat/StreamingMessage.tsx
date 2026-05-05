'use client'

import { AgentTraceCard }   from '@/components/chat/AgentTraceCard'
import { AssistantResponseBlocks } from '@/components/chat/AssistantResponseBlocks'
import { DBQueryExportCard } from '@/components/chat/DBQueryExportCard'
import { ErrorBanner }     from '@/components/ui/ErrorBanner'
import { IntentBadge }     from '@/components/chat/IntentBadge'
import { PreprocessingAdvisorCard } from '@/components/chat/PreprocessingAdvisorCard'
import { ToolCallCard }    from '@/components/chat/ToolCallCard'
import { ChartViewer }     from '@/components/visualization/ChartViewer'
import { TableViewer }     from '@/components/visualization/TableViewer'
import { MarkdownContent } from '@/components/chat/MarkdownContent'
import { extractResponseBlocks } from '@/lib/responseBlocks'
import { resolveApiUrl } from '@/lib/api'
import type {
  AgentTraceEntry,
  AssistantResponseBlock,
  ChartItem,
  DBQueryExport,
  PreprocessingIssues,
  TableItem,
  ToolCall,
} from '@/types'

const TOOL_DISPLAY_NAMES: Record<string, string> = {
  get_data_info:        '读取文件结构',
  plan_analysis:        '制定分析计划',
  plan_analysis_db:     '制定 DB 分析计划',
  execute_analysis:     '渲染图表与洞察',
  query_knowledge_base: '检索知识库',
  db_execute_sql:       '执行 SQL 查询',
  run_code:             '执行分析代码',
}

export interface StreamingState {
  statusMessage?: string
  content:  string
  intent?:  string
  logic?:   string
  domain?:  string
  tools:    ToolCall[]
  blocks:   AssistantResponseBlock[]
  agentTrace: AgentTraceEntry[]
  charts:   ChartItem[]
  tables:   TableItem[]
  preprocessingIssues?: PreprocessingIssues
  dbQueryExport?: DBQueryExport
  error:    boolean
  errorMessage?: string
}

interface StreamingMessageProps extends StreamingState {
  sessionId?: string
  onRetry: () => void
}

export function StreamingMessage({
  content,
  statusMessage,
  intent,
  logic,
  domain,
  tools,
  blocks,
  agentTrace,
  charts,
  tables,
  preprocessingIssues,
  dbQueryExport,
  sessionId,
  error,
  errorMessage,
  onRetry,
}: StreamingMessageProps) {
  const responseBlocks = extractResponseBlocks({ blocks })
  const renderBlocks = responseBlocks.length > 0

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', padding: '2px 0' }}>

      {!error && statusMessage && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <div style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: '8px',
            width: 'fit-content',
            padding: '8px 12px',
            borderRadius: '999px',
            background: 'color-mix(in srgb, var(--brand) 8%, transparent)',
            border: '1px solid color-mix(in srgb, var(--brand) 35%, transparent)',
            color: 'var(--text-muted)',
            fontSize: '13px',
          }}>
            <span style={{
              width: '8px',
              height: '8px',
              borderRadius: '50%',
              background: 'var(--brand)',
              boxShadow: '0 0 0 0 color-mix(in srgb, var(--brand) 40%, transparent)',
              animation: 'pulse-dot 1.4s ease-in-out infinite',
            }} />
            <span>{statusMessage}</span>
          </div>
          {statusMessage.includes('正在生成图表') && charts.length === 0 && (
            <div style={{
              display: 'flex',
              flexDirection: 'column',
              gap: '8px',
              padding: '14px 16px',
              borderRadius: 'var(--radius-lg)',
              border: '1px solid var(--border)',
              background: 'var(--surface)',
            }}>
              <div style={{
                height: '12px',
                borderRadius: '6px',
                background: 'color-mix(in srgb, var(--border) 80%, transparent)',
                animation: 'skeleton-pulse 1.6s ease-in-out infinite',
                width: '60%',
              }} />
              <div style={{
                height: '180px',
                borderRadius: 'var(--radius)',
                background: 'color-mix(in srgb, var(--border) 60%, transparent)',
                animation: 'skeleton-pulse 1.6s ease-in-out infinite 0.2s',
              }} />
            </div>
          )}
        </div>
      )}

      {intent && <IntentBadge primary={intent} logic={logic} domain={domain} />}

      {/* F17 Step1: 实时工具进度区——loading 期间主动展示，流式完成后收起 */}
      {!error && tools.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
          {tools.map((tool, i) => {
            const icon = tool.status === 'running' ? '⟳' : tool.status === 'error' ? '✕' : '✓'
            const iconColor = tool.status === 'running' ? 'var(--brand)' : tool.status === 'error' ? '#f85149' : 'var(--success)'
            const label = TOOL_DISPLAY_NAMES[tool.name] ?? tool.name
            const summary = tool.args_summary ? `（${tool.args_summary}）` : ''
            const duration = tool.duration_ms != null ? ` · ${(tool.duration_ms / 1000).toFixed(1)}s` : ''
            return (
              <div key={`${tool.name}-${i}`} style={{
                display: 'flex', alignItems: 'center', gap: '7px',
                fontSize: '12px', color: 'var(--text-muted)',
              }}>
                <span style={{
                  color: iconColor, fontWeight: 700, width: '14px', textAlign: 'center',
                  animation: tool.status === 'running' ? 'spin 1s linear infinite' : undefined,
                  display: 'inline-block',
                }}>
                  {icon}
                </span>
                <span>
                  {label}
                  {summary && <span style={{ opacity: 0.7 }}>{summary}</span>}
                  {duration && <span style={{ opacity: 0.5 }}>{duration}</span>}
                </span>
              </div>
            )
          })}
        </div>
      )}

      {tools.length > 0 && (
        <ToolCallCard tools={tools} streamDone={false} disconnected={error} />
      )}

      {agentTrace.length > 0 && (
        <AgentTraceCard traces={agentTrace} streamDone={false} />
      )}

      {preprocessingIssues && (
        <PreprocessingAdvisorCard
          issues={preprocessingIssues}
          sessionId={sessionId}
        />
      )}

      {dbQueryExport && <DBQueryExportCard data={dbQueryExport} />}

      {renderBlocks ? (
        <AssistantResponseBlocks
          blocks={responseBlocks}
          charts={charts}
          tables={tables}
          showCursor={!error}
          isStreaming={true}
        />
      ) : (
        <>
          <div style={{ fontSize: '16px' }}>
            {content
              ? <MarkdownContent content={content} showCursor={!error} />
              : <span style={{ color: 'var(--text-subtle)', fontSize: '14px' }}>
                  正在生成…
                  {!error && (
                    <span style={{
                      display:       'inline-block',
                      width:         '2px',
                      height:        '13px',
                      background:    'var(--text-muted)',
                      marginLeft:    '2px',
                      verticalAlign: 'text-bottom',
                      animation:     'cursor-blink 1s step-start infinite',
                    }} />
                  )}
                </span>
            }
          </div>

          {charts.length > 0 && (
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

          {tables.length > 0 && (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
              {tables.map(t => <TableViewer key={t.filename} table={t} />)}
            </div>
          )}
        </>
      )}

      {error && <ErrorBanner onRetry={onRetry} message={errorMessage} />}

    </div>
  )
}
