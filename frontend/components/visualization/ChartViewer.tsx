'use client'

import { useEffect, useRef, useState } from 'react'
import { resolveApiUrl } from '@/lib/api'

interface ChartViewerProps {
  filename: string
  height?: number
}

export function ChartViewer({ filename, height = 420 }: ChartViewerProps) {
  const [isLoaded, setIsLoaded]           = useState(false)
  const [isFullscreen, setIsFullscreen]   = useState(false)
  const [hasError, setHasError]           = useState(false)
  const iframeRef = useRef<HTMLIFrameElement>(null)

  // ESC 退出全屏
  useEffect(() => {
    if (!isFullscreen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isFullscreen])

  // 切换图表时重置加载状态
  useEffect(() => {
    setIsLoaded(false)
    setHasError(false)
  }, [filename])

  const src = resolveApiUrl(`/api/charts/${filename}`)

  const containerStyle: React.CSSProperties = isFullscreen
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

      {/* 加载骨架 */}
      {!isLoaded && !hasError && (
        <div style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: 'var(--surface)',
          zIndex: 1,
        }}>
          <span style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
            ⟳ 图表加载中...
          </span>
        </div>
      )}

      {/* 加载失败提示 */}
      {hasError && (
        <div style={{
          position: 'absolute',
          inset: 0,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          background: 'var(--surface)',
          zIndex: 1,
          flexDirection: 'column',
          gap: '8px',
        }}>
          <span style={{ fontSize: '24px' }}>📊</span>
          <span style={{ color: 'var(--error)', fontSize: '13px' }}>图表加载失败</span>
        </div>
      )}

      {/* iframe — sandbox 只保留 allow-scripts，去掉 allow-same-origin */}
      <iframe
        ref={iframeRef}
        src={src}
        sandbox="allow-scripts allow-same-origin"
        title={`图表：${filename}`}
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

      {/* 全屏切换按钮 */}
      <button
        onClick={() => setIsFullscreen(prev => !prev)}
        title={isFullscreen ? '退出全屏（ESC）' : '全屏查看'}
        style={{
          position: 'absolute',
          top: '10px',
          right: '10px',
          zIndex: 10,
          background: 'var(--surface-high)',
          border: '1px solid var(--border)',
          borderRadius: 'var(--radius)',
          color: 'var(--text-muted)',
          cursor: 'pointer',
          padding: '4px 8px',
          fontSize: '13px',
          lineHeight: 1,
          transition: 'color 0.15s',
        }}
      >
        {isFullscreen ? '✕ 退出' : '⛶'}
      </button>

    </div>
  )
}
