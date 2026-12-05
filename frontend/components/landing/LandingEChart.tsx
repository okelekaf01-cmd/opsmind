'use client'

import { useEffect, useRef } from 'react'

interface LandingEChartProps {
  option: Record<string, unknown>
  height?: number
  active?: boolean   // 仅 active=true 时才初始化，避免隐藏 tab 提前渲染
  className?: string
}

const BASE: Record<string, unknown> = {
  backgroundColor: 'transparent',
  animation: true,
  animationDuration: 900,
  animationEasing: 'cubicOut',
}

const AXIS_STYLE = {
  axisLine: { lineStyle: { color: 'rgba(255,255,255,0.08)' } },
  axisTick: { show: false },
  axisLabel: { color: 'rgba(255,255,255,0.32)', fontSize: 11 },
  splitLine: { lineStyle: { color: 'rgba(255,255,255,0.05)' } },
}

export { AXIS_STYLE }

export default function LandingEChart({
  option,
  height = 200,
  active = true,
  className = '',
}: LandingEChartProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!active || !containerRef.current) return

    let cancelled = false
    let chart: import('echarts').EChartsType | undefined
    let observer: ResizeObserver | undefined

    import('echarts').then(echarts => {
      if (cancelled || !containerRef.current) return

      chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' })
      chart.setOption({ ...BASE, ...option, animation: !window.matchMedia('(prefers-reduced-motion: reduce)').matches })
      observer = new ResizeObserver(() => chart?.resize())
      observer.observe(containerRef.current)
    })

    return () => {
      cancelled = true
      observer?.disconnect()
      chart?.dispose()
    }
  }, [active, option])

  return (
    <div
      ref={containerRef}
      className={className}
      style={{ height, width: '100%' }}
    />
  )
}
