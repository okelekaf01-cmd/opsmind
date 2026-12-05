'use client'

import { createContext, useContext, useEffect, useState } from 'react'
import Link from 'next/link'
import { workspaceApi, type ResultSnapshot } from '@/lib/workspace-api'
import type { WorkspaceRefBlock } from '@/types'

export const WorkspaceActions = createContext<null | ((block: WorkspaceRefBlock) => void)>(null)

export function WorkspaceCard({ block }: { block: WorkspaceRefBlock }) {
  const edit = useContext(WorkspaceActions)
  const [result, setResult] = useState<ResultSnapshot | null>(null)
  const [html, setHtml] = useState('')
  const [error, setError] = useState('')
  const [newer, setNewer] = useState(false)
  useEffect(() => {
    let active = true
    const api = workspaceApi(block.project_id)
    if (block.result_id) void api.result(block.result_id).then(value => { if (active) setResult(value) }).catch(() => { if (active) setError('历史结果暂时不可用，可重新加载。') })
    if (block.operation_id) void api.chartHtml(block.operation_id).then(value => { if (active) setHtml(value) }).catch(() => { if (active) setError('图表暂时不可用，历史查询结果仍保留。') })
    void api.overview().then(value => {
      const assets = block.kind === 'query' ? value.queries : block.kind === 'chart' ? value.charts : value.dashboards
      if (active) setNewer(assets.some(a => a.id === block.id && a.revision > block.revision))
    }).catch(() => {})
    return () => { active = false }
  }, [block.project_id, block.result_id, block.operation_id, block.id, block.revision, block.kind])
  return <section className="rounded-xl border border-[var(--layer-border)] bg-[var(--surface)] p-4" aria-label={`${block.title}成果卡片`}>
    <div className="flex flex-wrap items-center justify-between gap-3"><div><div className="text-xs text-[var(--text-muted)]">{({ query: '查询', chart: '图表', dashboard: '看板' })[block.kind]} · v{block.revision} · {block.status === 'review' ? '待审阅' : '已保存'}{newer && ' · 已有更新版本'}</div><h3 className="mt-1 font-semibold text-[var(--text-bright)]">{block.title}</h3></div>
      {edit ? <button className="min-h-11 rounded-lg border border-[var(--border)] px-3 text-sm text-[var(--brand)]" onClick={() => edit(block)}>查看与编辑</button> : <Link className="min-h-11 py-3 text-sm text-[var(--brand)]" href={`/database/${encodeURIComponent(block.project_id)}?conversation=${encodeURIComponent(block.session_id)}&draft=${block.draft_id ?? ''}`}>继续协作 / 编辑</Link>}</div>
    {error && <p role="status" className="mt-3 text-sm text-[var(--error)]">{error}</p>}
    {result && <><p className="my-3 text-xs leading-5 text-[var(--text-muted)]">{result.row_count} 行 · {result.completeness === 'complete' ? '查询完整' : '截断预览'} · 口径{result.semantic_status === 'confirmed' ? '已确认' : '待确认'} · {new Date(result.queried_at).toLocaleString('zh-CN')}</p>
      {!html && <div className="max-w-full overflow-x-auto"><table className="w-full text-left text-sm"><thead><tr>{result.columns.map(c => <th key={c} className="border-b border-[var(--border)] px-2 py-2 font-medium">{c}</th>)}</tr></thead><tbody>{result.rows?.slice(0, 6).map((row, i) => <tr key={i}>{result.columns.map(c => <td key={c} className="border-b border-[var(--layer-border)] px-2 py-2">{row[c] == null ? '—' : String(row[c])}</td>)}</tr>)}</tbody></table>{result.row_count > 6 && <p className="mt-2 text-xs text-[var(--text-muted)]">显示前 6 行，完整快照可在编辑面板查看。</p>}</div>}
      <details className="mt-3 text-xs text-[var(--text-muted)]"><summary className="cursor-pointer py-2">查询依据与参数</summary><pre className="overflow-auto whitespace-pre-wrap p-2">{result.sql}</pre><pre className="p-2">{JSON.stringify(result.parameters, null, 2)}</pre></details></>}
    {html && <iframe title={block.title} srcDoc={html} sandbox="allow-scripts" className="mt-3 h-[440px] w-full rounded-lg border-0 bg-white" />}
    {block.kind === 'dashboard' && <p className="mt-3 text-sm text-[var(--text-muted)]">审阅图表组合、布局与公共参数映射后保存。整批刷新沿用专业看板入口。</p>}
  </section>
}
