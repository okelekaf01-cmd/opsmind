'use client'

import type { CSSProperties } from 'react'
import { MarkdownContent } from '@/components/chat/MarkdownContent'
import { WorkspaceCard } from '@/components/chat/WorkspaceCard'
import { ChartViewer } from '@/components/visualization/ChartViewer'
import { TableViewer } from '@/components/visualization/TableViewer'
import {
  getParagraphBlockText,
  resolveChartRefBlock,
  resolveTableRefBlock,
} from '@/lib/responseBlocks'
import { resolveApiUrl } from '@/lib/api'
import type {
  AssistantResponseBlock,
  ChartItem,
  TableItem,
} from '@/types'

interface AssistantResponseBlocksProps {
  blocks: AssistantResponseBlock[]
  charts?: ChartItem[]
  tables?: TableItem[]
  showCursor?: boolean
  isStreaming?: boolean
}

const stackStyle: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
}

const missingRefStyle: CSSProperties = {
  padding: '14px 16px',
  borderRadius: 'var(--radius-lg)',
  border: '1px dashed var(--border)',
  background: 'color-mix(in srgb, var(--surface) 84%, transparent)',
  color: 'var(--text-subtle)',
  fontSize: '13px',
}

function renderChartItem(item: ChartItem) {
  if (item.type === 'png') {
    return (
      <a
        href={resolveApiUrl(item.download_url ?? item.url)}
        download={item.download_filename ?? item.filename}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '6px',
          padding: '7px 14px',
          borderRadius: 'var(--radius)',
          border: '1px solid var(--border)',
          background: 'var(--surface)',
          color: 'var(--text-muted)',
          fontSize: '13px',
          textDecoration: 'none',
          width: 'fit-content',
        }}
      >
        ↓ 下载静态图（{item.chart_type ?? 'PNG'}）
      </a>
    )
  }

  return (
    <div style={{ width: '100%', maxWidth: '100%', minWidth: 0, overflow: 'hidden' }}>
      <ChartViewer chart={item} />
    </div>
  )
}

export function AssistantResponseBlocks({
  blocks,
  charts = [],
  tables = [],
  showCursor = false,
  isStreaming = false,
}: AssistantResponseBlocksProps) {
  const lastParagraphIndex = [...blocks]
    .reverse()
    .findIndex(block => block.type === 'paragraph')
  const paragraphCursorIndex =
    lastParagraphIndex === -1 ? -1 : blocks.length - 1 - lastParagraphIndex

  return (
    <div style={stackStyle}>
      {blocks.map((block, index) => {
        if (block.type === 'workspace_ref') return <WorkspaceCard key={`${block.id}-${block.revision}-${index}`} block={block} />
        const key = block.id ?? `${block.type}-${index}`

        if (block.type === 'paragraph') {
          const text = getParagraphBlockText(block)
          if (!text) return null
          return (
            <div key={key} style={{ fontSize: '16px' }}>
              <MarkdownContent
                content={text}
                showCursor={showCursor && index === paragraphCursorIndex}
              />
            </div>
          )
        }

        if (block.type === 'chart_ref') {
          const chart = resolveChartRefBlock(block, charts)
          return (
            <div key={key}>
              {chart ? renderChartItem(chart) : (
                <div style={missingRefStyle}>
                  {isStreaming ? '图表引用正在准备中…' : '图表引用暂时不可用'}
                </div>
              )}
            </div>
          )
        }

        const table = resolveTableRefBlock(block, tables)
        // 流式期间未命中 ref 时不展示占位（等 tables SSE 到达后会自动重渲染）
        if (!table && isStreaming) return null
        return (
          <div key={key}>
            {table ? <TableViewer table={table} /> : (
              <div style={missingRefStyle}>表格数据暂无法显示</div>
            )}
          </div>
        )
      })}
    </div>
  )
}
