'use client'

import { useState } from 'react'
import { resolveApiUrl } from '@/lib/api'
import type { TableItem } from '@/types'

interface TableViewerProps {
  table: TableItem
}

export function TableViewer({ table }: TableViewerProps) {
  const [isLoaded, setIsLoaded] = useState(false)
  const [hasError, setHasError] = useState(false)
  const downloadUrl = table.download_url ? resolveApiUrl(table.download_url) : null
  const downloadName = table.download_filename ?? table.filename
  const downloadLabel = downloadName.toLowerCase().endsWith('.csv') ? '下载 CSV' : '下载 XLSX'

  return (
    <div
      style={{
        position: 'relative',
        borderRadius: 'var(--radius-lg)',
        border: '1px solid var(--border)',
        background: 'var(--surface)',
        overflow: 'hidden',
      }}
    >
      {!isLoaded && !hasError && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'var(--surface)',
            zIndex: 1,
            minHeight: '120px',
          }}
        >
          <span style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
            表格加载中...
          </span>
        </div>
      )}

      {hasError && (
        <div
          style={{
            padding: '24px',
            textAlign: 'center',
            color: 'var(--text-muted)',
            fontSize: '13px',
            minHeight: '80px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          表格加载失败：{table.filename}
        </div>
      )}

      {downloadUrl && (
        <a
          href={downloadUrl}
          download={downloadName}
          style={{
            position: 'absolute',
            top: '10px',
            right: '10px',
            zIndex: 10,
            display: 'inline-flex',
            alignItems: 'center',
            gap: '6px',
            padding: '5px 9px',
            borderRadius: 'var(--radius)',
            border: '1px solid var(--border)',
            background: 'var(--surface-high)',
            color: 'var(--text-muted)',
            fontSize: '12px',
            textDecoration: 'none',
          }}
        >
          {downloadLabel}
        </a>
      )}

      <iframe
        src={resolveApiUrl(table.url)}
        sandbox="allow-scripts"
        title={`Table: ${table.filename}`}
        onLoad={() => setIsLoaded(true)}
        onError={() => {
          setIsLoaded(true)
          setHasError(true)
        }}
        style={{
          display: hasError ? 'none' : 'block',
          width: '100%',
          height: '300px',
          border: 'none',
          background: 'transparent',
        }}
      />
    </div>
  )
}
