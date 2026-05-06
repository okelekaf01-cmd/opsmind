'use client'

import { useEffect, useRef, useState } from 'react'
import { getDataSpaceGraph } from '@/lib/api'
import type { DataSpaceGraphResponse } from '@/types'

interface Props {
  spaceId: string
  height?: number
}

const CATEGORY_COLORS = [
  '#4C78A8', '#54A24B', '#F58518', '#E45756',
  '#72B7B2', '#B279A2', '#FF9DA6', '#9D755D',
  '#59A14F', '#EDC948', '#AF7AA1', '#76B7B2',
]

export default function KnowledgeGraph({ spaceId, height = 520 }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [data, setData] = useState<DataSpaceGraphResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    getDataSpaceGraph(spaceId)
      .then(r => { if (!cancelled) setData(r) })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : '加载失败') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [spaceId])

  useEffect(() => {
    if (!data || data.nodes.length === 0 || !containerRef.current) return

    let cancelled = false

    import('echarts').then(echarts => {
      if (cancelled || !containerRef.current) return

      const existing = (containerRef.current as HTMLDivElement & { _ec?: unknown })._ec as { dispose?: () => void } | undefined
      existing?.dispose?.()

      const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' })
      ;(containerRef.current as HTMLDivElement & { _ec: unknown })._ec = chart

      chart.setOption({
        tooltip: {
          formatter: (params: { dataType?: string; data?: { name?: string; label?: string; value?: number; source?: string; target?: string } }) => {
            if (params.dataType === 'edge') {
              const d = params.data ?? {}
              return `<b>${d.source} → ${d.target}</b><br/>${d.label ?? ''}<br/>置信度: ${((d.value ?? 0) * 100).toFixed(0)}%`
            }
            return `<b>${params.data?.name ?? ''}</b>`
          },
        },
        legend: {
          data: (data.categories ?? []).map(c => c.name),
          orient: 'vertical',
          left: 12,
          top: 12,
          textStyle: { color: '#aaa', fontSize: 11 },
        },
        series: [{
          type: 'graph',
          layout: 'force',
          roam: true,
          draggable: true,
          force: {
            repulsion: 300,
            edgeLength: [120, 280],
            gravity: 0.08,
          },
          data: data.nodes.map(n => ({
            ...n,
            itemStyle: { color: CATEGORY_COLORS[n.category % CATEGORY_COLORS.length] },
          })),
          edges: data.edges,
          edgeSymbol: ['none', 'none'],
          edgeLabel: {
            show: true,
            fontSize: 9,
            formatter: (p: { data?: { label?: string } }) => (p.data?.label ?? '').length > 18
              ? (p.data?.label ?? '').slice(0, 16) + '…'
              : (p.data?.label ?? ''),
          },
          label: {
            show: true,
            fontSize: 11,
            color: '#ccc',
          },
          lineStyle: {
            opacity: 0.6,
            curveness: 0.15,
          },
          emphasis: {
            focus: 'adjacency',
            lineStyle: { width: 2.5 },
          },
        }],
      })

      const ro = new ResizeObserver(() => chart.resize())
      ro.observe(containerRef.current)
      ;(containerRef.current as HTMLDivElement & { _ro: ResizeObserver })._ro = ro
    })

    return () => {
      cancelled = true
      const el = containerRef.current as (HTMLDivElement & { _ec?: { dispose?: () => void }; _ro?: ResizeObserver }) | null
      el?._ro?.disconnect()
      el?._ec?.dispose?.()
    }
  }, [data])

  if (loading) {
    return (
      <div style={{ height, display: 'grid', placeItems: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
        加载关系图谱…
      </div>
    )
  }

  if (error) {
    return (
      <div style={{ height, display: 'grid', placeItems: 'center', color: '#f85149', fontSize: 13 }}>
        {error}
      </div>
    )
  }

  if (!data || data.nodes.length === 0) {
    return (
      <div style={{ height, display: 'grid', placeItems: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
        暂无关系图谱数据，请先完成数据导入与知识库构建。
      </div>
    )
  }

  return (
    <div
      ref={containerRef}
      style={{ height, width: '100%', borderRadius: 14, overflow: 'hidden' }}
    />
  )
}
