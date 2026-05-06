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
  const [chartError, setChartError] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    getDataSpaceGraph(spaceId)
      .then(r => {
        if (!cancelled) {
          setData(r)
          if (r.nodes.length === 0 && r.edges.length === 0) {
            setError('图谱数据为空，请确认知识库已构建完成')
          }
        }
      })
      .catch(err => { if (!cancelled) setError(err instanceof Error ? err.message : '加载失败') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [spaceId])

  useEffect(() => {
    if (!data || data.nodes.length === 0 || !containerRef.current) return

    let cancelled = false
    setChartError(false)

    import('echarts')
      .then(echarts => {
        if (cancelled || !containerRef.current) return

        const existing = (containerRef.current as HTMLDivElement & { _ec?: unknown })._ec as { dispose?: () => void } | undefined
        existing?.dispose?.()

        const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' })
        ;(containerRef.current as HTMLDivElement & { _ec: unknown })._ec = chart

        chart.setOption({
          tooltip: {
            formatter: (params: { dataType?: string; data?: Record<string, unknown> }) => {
              if (params.dataType === 'edge') {
                const d = params.data ?? {}
                return `<b>${d.source ?? ''} → ${d.target ?? ''}</b><br/>${d.label ?? ''}<br/>置信度: ${(((d.value as number) ?? 0) * 100).toFixed(0)}%`
              }
              return `<b>${(params.data as Record<string, unknown>)?.name ?? ''}</b>`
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
            // ECharts graph type 要求 series 里声明 categories，
            // 否则 nodes.category 索引无法解析 → 整图不渲染
            categories: data.categories ?? [],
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
      .catch(() => {
        if (!cancelled) setChartError(true)
      })

    return () => {
      cancelled = true
      const el = containerRef.current as (HTMLDivElement & { _ec?: { dispose?: () => void }; _ro?: ResizeObserver }) | null
      el?._ro?.disconnect()
      el?._ec?.dispose?.()
    }
  }, [data])

  const summaryText = data && data.nodes.length > 0
    ? `${data.nodes.length} 张表 · ${data.edges.length} 条关联`
    : null

  return (
    <div style={{ display: 'grid', gap: 8 }}>
      {loading && (
        <div style={{ height, display: 'grid', placeItems: 'center', color: 'var(--text-muted)', fontSize: 13 }}>
          加载关系图谱…
        </div>
      )}

      {error && !loading && (
        <div style={{ height: 80, display: 'grid', placeItems: 'center', color: '#f85149', fontSize: 13 }}>
          {error}
        </div>
      )}

      {!loading && !error && summaryText && (
        <div style={{ color: 'var(--text-muted)', fontSize: 12 }}>
          {summaryText}
          {chartError && <span style={{ color: '#f85149', marginLeft: 12 }}>（图表渲染失败，请刷新重试）</span>}
        </div>
      )}

      {!loading && !error && data && data.nodes.length > 0 && !chartError && (
        <div
          ref={containerRef}
          style={{ height, width: '100%', borderRadius: 14, overflow: 'hidden' }}
        />
      )}

      {/* 兜底：图表渲染失败时显示表名列表 */}
      {!loading && !error && chartError && data && data.nodes.length > 0 && (
        <div style={{
          maxHeight: height, overflowY: 'auto', display: 'flex', flexWrap: 'wrap', gap: 6,
        }}>
          {data.nodes.map(n => (
            <span key={n.id} style={{
              display: 'inline-block', padding: '4px 10px', borderRadius: 8,
              background: CATEGORY_COLORS[n.category % CATEGORY_COLORS.length] + '33',
              border: `1px solid ${CATEGORY_COLORS[n.category % CATEGORY_COLORS.length]}66`,
              color: 'var(--text)', fontSize: 12, fontFamily: 'monospace',
            }}>
              {n.name}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
