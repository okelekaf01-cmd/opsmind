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
  // store chart instance ref so resize observer can access it
  const chartRef = useRef<unknown>(null)

  useEffect(() => {
    if (!active || !containerRef.current) return

    let cancelled = false

    import('echarts').then(echarts => {
      if (cancelled || !containerRef.current) return

      const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' })
      chartRef.current = chart
      chart.setOption({ ...BASE, ...option })

      const ro = new ResizeObserver(() => {
        chart.resize()
      })
      ro.observe(containerRef.current)

      // cleanup stored so we can call dispose
      ;(containerRef.current as HTMLDivElement & { _chart: unknown })._chart = chart
      ;(containerRef.current as HTMLDivElement & { _ro: ResizeObserver })._ro = ro
    })

    return () => {
      cancelled = true
      const el = containerRef.current as (HTMLDivElement & { _chart: unknown; _ro: ResizeObserver }) | null
      if (el) {
        el._ro?.disconnect()
        ;(el._chart as { dispose?: () => void } | null)?.dispose?.()
      }
      chartRef.current = null
    }
  // option は参照で変わるので stringify で比較
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active])

  // option 更新時だけ setOption
  useEffect(() => {
    const el = containerRef.current as (HTMLDivElement & { _chart: unknown }) | null
    const chart = el?._chart as { setOption?: (o: unknown) => void } | null
    if (chart?.setOption) {
      chart.setOption({ ...BASE, ...option })
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(option)])

  return (
    <div
      ref={containerRef}
      className={className}
      style={{ height, width: '100%' }}
    />
  )
}
