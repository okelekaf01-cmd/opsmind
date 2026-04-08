'use client'

import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { resolveApiUrl } from '@/lib/api'
import type { ChartItem } from '@/types'

interface ChartViewerProps {
  chart: ChartItem
  height?: number
}

const actionButtonStyle: CSSProperties = {
  position: 'absolute',
  top: '10px',
  zIndex: 10,
  background: 'var(--surface-high)',
  border: '1px solid var(--border)',
  borderRadius: 'var(--radius)',
  color: 'var(--text-muted)',
  cursor: 'pointer',
  padding: '4px 8px',
  fontSize: '13px',
  lineHeight: 1,
  textDecoration: 'none',
}

export function ChartViewer({ chart, height = 420 }: ChartViewerProps) {
  const [isLoaded, setIsLoaded] = useState(false)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [hasError, setHasError] = useState(false)
  const iframeRef = useRef<HTMLIFrameElement>(null)

  useEffect(() => {
    if (!isFullscreen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isFullscreen])

  useEffect(() => {
    setIsLoaded(false)
    setHasError(false)
  }, [chart.filename, chart.url])

  const src = resolveApiUrl(chart.url)
  const downloadUrl = resolveApiUrl(chart.download_url ?? chart.url)
  const downloadName = chart.download_filename ?? chart.filename

  const containerStyle: CSSProperties = isFullscreen
    ? {
        position: 'fixed',
        inset: 0,
        zIndex: 50,
        background: 'var(--bg)',
        padding: '16px',
        display: 'flex',
        flexDirection: 'column',
        gap: '8px',
      }
    : {
        position: 'relative',
        height: `${height}px`,
        borderRadius: 'var(--radius-lg)',
        overflow: 'hidden',
        border: '1px solid var(--border)',
        background: 'var(--surface)',
      }

  return (
    <div style={containerStyle}>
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
          }}
        >
          <span style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
            图表加载中...
          </span>
        </div>
      )}

      {hasError && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'var(--surface)',
            zIndex: 1,
            flexDirection: 'column',
            gap: '8px',
          }}
        >
          <span style={{ fontSize: '24px' }}>!</span>
          <span style={{ color: 'var(--error)', fontSize: '13px' }}>图表加载失败</span>
        </div>
      )}

      <iframe
        ref={iframeRef}
        src={src}
        sandbox="allow-scripts allow-same-origin"
        title={`Chart: ${chart.filename}`}
        onLoad={() => setIsLoaded(true)}
        onError={() => setHasError(true)}
        style={{
          width: '100%',
          height: isFullscreen ? '100%' : `${height}px`,
          border: 'none',
          background: 'transparent',
          flex: isFullscreen ? 1 : undefined,
          display: hasError ? 'none' : 'block',
        }}
      />

      <a
        href={downloadUrl}
        download={downloadName}
        style={{ ...actionButtonStyle, left: '10px' }}
      >
        下载
      </a>

      <button
        onClick={() => setIsFullscreen(prev => !prev)}
        title={isFullscreen ? '退出全屏（ESC）' : '全屏查看'}
        style={{ ...actionButtonStyle, right: '10px' }}
      >
        {isFullscreen ? '退出' : '全屏'}
      </button>
    </div>
  )
}
