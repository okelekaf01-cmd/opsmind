'use client'

import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { resolveApiUrl } from '@/lib/api'
import type { ChartItem } from '@/types'

interface ChartViewerProps {
  chart: ChartItem
  height?: number
}

interface DrilldownPoint {
  chartType: string
  pointData: {
    x?: unknown
    y?: unknown
    z?: unknown
    label?: string | null
    value?: unknown
    seriesName?: string | null
    pointIndex?: number
    curveNumber?: number
  }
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

const panelStyle: CSSProperties = {
  position: 'absolute',
  bottom: 0,
  left: 0,
  right: 0,
  background: 'var(--surface-high)',
  borderTop: '1px solid var(--border)',
  padding: '10px 14px',
  fontSize: '12px',
  zIndex: 20,
  maxHeight: '140px',
  overflowY: 'auto',
}

export function ChartViewer({ chart, height = 420 }: ChartViewerProps) {
  const [isLoaded, setIsLoaded] = useState(false)
  const [isFullscreen, setIsFullscreen] = useState(false)
  const [hasError, setHasError] = useState(false)
  const [drilldown, setDrilldown] = useState<DrilldownPoint | null>(null)
  const iframeRef = useRef<HTMLIFrameElement>(null)

  useEffect(() => {
    if (!isFullscreen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isFullscreen])

  // 全屏切换后触发 Plotly 响应式重绘：100ms 等 CSS 更新，400ms 补发一次兜底
  useEffect(() => {
    if (!isFullscreen || !iframeRef.current) return
    const iframe = iframeRef.current
    const trigger = () => {
      try { iframe.contentWindow?.dispatchEvent(new Event('resize')) } catch {}
    }
    const t1 = setTimeout(trigger, 100)
    const t2 = setTimeout(trigger, 400)
    return () => { clearTimeout(t1); clearTimeout(t2) }
  }, [isFullscreen])

  useEffect(() => {
    setIsLoaded(false)
    setHasError(false)
    setDrilldown(null)
  }, [chart.filename, chart.url])

  // 监听 iframe 发来的 drilldown postMessage
  useEffect(() => {
    const handler = (event: MessageEvent) => {
      if (!event.data || event.data.type !== 'drilldown') return
      const iframe = iframeRef.current
      if (!iframe) return
      setDrilldown({
        chartType: event.data.chartType,
        pointData: event.data.pointData,
      })
    }
    window.addEventListener('message', handler)
    return () => window.removeEventListener('message', handler)
  }, [])

  const src = resolveApiUrl(chart.url)
  const downloadUrl = resolveApiUrl(chart.download_url ?? chart.url)
  const downloadName = chart.download_filename ?? chart.filename

  const containerStyle: CSSProperties = isFullscreen
    ? {
        position: 'fixed',
        inset: 0,
        zIndex: 9999,  // F13: 高于侧边栏，确保真正全屏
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

      {drilldown && (
        <div style={panelStyle}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px' }}>
            <span style={{ fontWeight: 600, color: 'var(--text)' }}>
              数据点详情 · {drilldown.chartType}
            </span>
            <button
              onClick={() => setDrilldown(null)}
              style={{ background: 'none', border: 'none', cursor: 'pointer',
                       color: 'var(--text-muted)', fontSize: '14px', padding: 0 }}
            >
              ✕
            </button>
          </div>
          <table style={{ borderCollapse: 'collapse', width: '100%' }}>
            <tbody>
              {Object.entries(drilldown.pointData)
                .filter(([, v]) => v !== null && v !== undefined)
                .map(([k, v]) => (
                  <tr key={k}>
                    <td style={{ color: 'var(--text-muted)', paddingRight: '12px',
                                 paddingBottom: '2px', whiteSpace: 'nowrap' }}>{k}</td>
                    <td style={{ color: 'var(--text)', fontWeight: 500 }}>{String(v)}</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
