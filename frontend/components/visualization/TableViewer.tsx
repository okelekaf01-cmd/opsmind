'use client'

import { useState } from 'react'
import type { TableItem } from '@/types'
import { resolveApiUrl } from '@/lib/api'

interface TableViewerProps {
  table: TableItem
}

export function TableViewer({ table }: TableViewerProps) {
  const [isLoaded, setIsLoaded] = useState(false)
  const [hasError, setHasError] = useState(false)

  return (
    <div
      style={{
        position:     'relative',
        borderRadius: 'var(--radius-lg)',
        border:       '1px solid var(--border)',
        background:   'var(--surface)',
        overflow:     'hidden',
      }}
    >
      {/* Loading skeleton */}
      {!isLoaded && !hasError && (
        <div
          style={{
            position:       'absolute',
            inset:          0,
            display:        'flex',
            alignItems:     'center',
            justifyContent: 'center',
            background:     'var(--surface)',
            zIndex:         1,
            minHeight:      '120px',
          }}
        >
          <span style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
            表格加载中...
          </span>
        </div>
      )}

      {/* Error fallback */}
      {hasError && (
        <div
          style={{
            padding:   '24px',
            textAlign: 'center',
            color:     'var(--text-muted)',
            fontSize:  '13px',
            minHeight: '80px',
            display:   'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          表格加载失败：{table.filename}
        </div>
      )}

      <iframe
        src={resolveApiUrl(table.url)}
        sandbox="allow-scripts"
        title={`表格：${table.filename}`}
        onLoad={() => setIsLoaded(true)}
        onError={() => { setIsLoaded(true); setHasError(true) }}
        style={{
          display:      hasError ? 'none' : 'block',
          width:        '100%',
          height:       '300px',
          border:       'none',
          background:   'transparent',
        }}
      />
    </div>
  )
}
