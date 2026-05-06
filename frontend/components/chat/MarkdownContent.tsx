'use client'

import React from 'react'

// ── 行内格式（**bold**, *italic*, `code`）────────────────────
function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/)
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**')) {
      return (
        <strong key={i} style={{ fontWeight: 600, color: 'var(--text-bright)' }}>
          {part.slice(2, -2)}
        </strong>
      )
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
      return <em key={i}>{part.slice(1, -1)}</em>
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={i} style={{
          fontFamily:   'monospace',
          fontSize:     '0.875em',
          background:   'rgba(255,255,255,0.07)',
          padding:      '1px 5px',
          borderRadius: '4px',
          color:        'var(--text-bright)',
        }}>
          {part.slice(1, -1)}
        </code>
      )
    }
    return <React.Fragment key={i}>{part}</React.Fragment>
  })
}

// ── 标题样式 ────────────────────────────────────────────────
const headingStyle = (size: string, mt: string): React.CSSProperties => ({
  fontSize:    size,
  fontWeight:  600,
  color:       'var(--text-bright)',
  marginTop:   mt,
  marginBottom: '10px',
  lineHeight:  1.35,
  letterSpacing: '-0.01em',
})

const CursorSpan = () => (
  <span style={{
    display:       'inline-block',
    width:         '2px',
    height:        '15px',
    background:    'var(--text-muted)',
    marginLeft:    '2px',
    verticalAlign: 'text-bottom',
    animation:     'cursor-blink 1s step-start infinite',
  }} />
)

// ── GFM 表格识别 ────────────────────────────────────────────
function isTableRow(line: string): boolean {
  const t = line.trim()
  return t.startsWith('|') && t.endsWith('|') && t.length > 2 && t.indexOf('|', 1) > 0
}

function isTableSeparator(line: string): boolean {
  // |---|---| 或 | --- | :---: | ---: | 等
  const t = line.trim()
  if (!t.startsWith('|') || !t.endsWith('|')) return false
  return /^\|[\s\-:|]+\|$/.test(t) && t.includes('-')
}

function parseTableRow(line: string): string[] {
  const t = line.trim()
  // 去掉首尾的 |，再按 | 切分（注意：暂不处理转义 \| 这种边缘情况）
  return t.slice(1, -1).split('|').map(c => c.trim())
}

// ── 主渲染器 ────────────────────────────────────────────────
export function MarkdownContent({ content, showCursor = false }: { content: string; showCursor?: boolean }) {
  const lines = content.split('\n')
  const elements: React.ReactNode[] = []
  let listBuffer: { type: 'ul' | 'ol'; items: string[] } | null = null
  let codeBuffer: string[] | null = null
  let tableBuffer: { headers: string[]; rows: string[][] } | null = null
  let key = 0

  const flushTable = () => {
    if (!tableBuffer) return
    const { headers, rows } = tableBuffer
    elements.push(
      <div key={key++} style={{ overflowX: 'auto', margin: '10px 0 14px' }}>
        <table style={{
          borderCollapse: 'collapse',
          width: '100%',
          fontSize: '13.5px',
          background: 'rgba(255,255,255,0.02)',
          borderRadius: '8px',
          overflow: 'hidden',
          border: '1px solid rgba(255,255,255,0.08)',
        }}>
          <thead>
            <tr style={{ background: 'rgba(255,255,255,0.05)' }}>
              {headers.map((h, i) => (
                <th key={i} style={{
                  padding: '10px 14px',
                  textAlign: 'left',
                  fontWeight: 600,
                  color: 'var(--text-bright)',
                  borderBottom: '1px solid rgba(255,255,255,0.1)',
                  whiteSpace: 'nowrap',
                }}>
                  {renderInline(h)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, ri) => (
              <tr key={ri} style={{
                borderBottom: ri < rows.length - 1 ? '1px solid rgba(255,255,255,0.04)' : 'none',
              }}>
                {row.map((cell, ci) => (
                  <td key={ci} style={{
                    padding: '8px 14px',
                    color: 'var(--text)',
                    lineHeight: 1.6,
                    verticalAlign: 'top',
                  }}>
                    {renderInline(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
    tableBuffer = null
  }

  const flushList = () => {
    if (!listBuffer) return
    const isOrdered = listBuffer.type === 'ol'
    elements.push(
      isOrdered
        ? (
          <ol key={key++} style={{ paddingLeft: '22px', display: 'flex', flexDirection: 'column', gap: '5px', margin: '6px 0 10px', listStyleType: 'decimal' }}>
            {listBuffer.items.map((item, i) => (
              <li key={i} style={{ lineHeight: 1.75, color: 'var(--text)' }}>{renderInline(item)}</li>
            ))}
          </ol>
        ) : (
          <ul key={key++} style={{ paddingLeft: '20px', display: 'flex', flexDirection: 'column', gap: '5px', margin: '6px 0 10px', listStyleType: 'disc' }}>
            {listBuffer.items.map((item, i) => (
              <li key={i} style={{ lineHeight: 1.75, color: 'var(--text)' }}>{renderInline(item)}</li>
            ))}
          </ul>
        )
    )
    listBuffer = null
  }

  const flushCode = () => {
    if (!codeBuffer) return
    elements.push(
      <pre key={key++} style={{
        background:   'var(--code-bg)',
        border:       '1px solid var(--code-border)',
        borderRadius: '8px',
        padding:      '14px 16px',
        overflow:     'auto',
        fontSize:     '13px',
        lineHeight:   1.6,
        fontFamily:   'monospace',
        color:        'var(--text-bright)',
        margin:       '8px 0 12px',
      }}>
        <code>{codeBuffer.join('\n')}</code>
      </pre>
    )
    codeBuffer = null
  }

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]

    // 代码块
    if (line.startsWith('```')) {
      if (codeBuffer === null) {
        flushList(); flushTable()
        codeBuffer = []
      } else {
        flushCode()
      }
      continue
    }
    if (codeBuffer !== null) {
      codeBuffer.push(line)
      continue
    }

    // GFM 表格：当前行是 table row，下一行是 separator → 进入 table mode
    if (tableBuffer === null && isTableRow(line) && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      flushList()
      tableBuffer = {
        headers: parseTableRow(line),
        rows: [],
      }
      i++ // 跳过 separator 行
      continue
    }
    // table mode 中：累计行直到遇到非 table row
    if (tableBuffer !== null) {
      if (isTableRow(line)) {
        tableBuffer.rows.push(parseTableRow(line))
        continue
      }
      flushTable() // 表格结束，继续处理当前行
    }

    // 分割线
    if (/^---+$/.test(line.trim()) || /^===+$/.test(line.trim())) {
      flushList()
      elements.push(
        <hr key={key++} style={{ border: 'none', borderTop: '1px solid rgba(255,255,255,0.07)', margin: '16px 0' }} />
      )
      continue
    }

    // 标题
    if (line.startsWith('### ')) {
      flushList()
      elements.push(<h3 key={key++} style={headingStyle('17px', '20px')}>{renderInline(line.slice(4))}</h3>)
      continue
    }
    if (line.startsWith('## ')) {
      flushList()
      elements.push(<h2 key={key++} style={headingStyle('19px', '24px')}>{renderInline(line.slice(3))}</h2>)
      continue
    }
    if (line.startsWith('# ')) {
      flushList()
      elements.push(<h1 key={key++} style={headingStyle('22px', '28px')}>{renderInline(line.slice(2))}</h1>)
      continue
    }

    // 无序列表
    if (/^[-*] /.test(line)) {
      if (!listBuffer || listBuffer.type !== 'ul') { flushList(); listBuffer = { type: 'ul', items: [] } }
      listBuffer.items.push(line.slice(2))
      continue
    }

    // 有序列表
    const olMatch = line.match(/^\d+\.\s(.*)/)
    if (olMatch) {
      if (!listBuffer || listBuffer.type !== 'ol') { flushList(); listBuffer = { type: 'ol', items: [] } }
      listBuffer.items.push(olMatch[1])
      continue
    }

    // 空行
    if (line.trim() === '') {
      flushList()
      elements.push(<div key={key++} style={{ height: '8px' }} />)
      continue
    }

    // 普通段落
    flushList()
    elements.push(
      <p key={key++} style={{ lineHeight: 1.8, margin: 0, color: 'var(--text)' }}>
        {renderInline(line)}
      </p>
    )
  }

  flushList()
  flushCode()
  flushTable()

  // 将光标追加到最后一个元素内（inline）
  if (showCursor && elements.length > 0) {
    const last = elements[elements.length - 1]
    if (React.isValidElement(last) && (last.type === 'p' || last.type === 'h1' || last.type === 'h2' || last.type === 'h3')) {
      elements[elements.length - 1] = React.cloneElement(
        last as React.ReactElement<{ children: React.ReactNode }>,
        {},
        ...(Array.isArray((last.props as { children: React.ReactNode }).children)
          ? (last.props as { children: React.ReactNode[] }).children
          : [(last.props as { children: React.ReactNode }).children]),
        <CursorSpan key="cursor" />,
      )
    } else {
      elements.push(<CursorSpan key="cursor" />)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
      {elements}
    </div>
  )
}
