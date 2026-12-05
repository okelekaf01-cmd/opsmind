'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, LayoutDashboard, Plus, RefreshCw, Save, Sparkles, Trash2 } from 'lucide-react'
import { isActive, workspaceApi } from '@/lib/workspace-api'
import type { Asset, ChartDefinition, DashboardBatch, DashboardCard, DashboardDraft, QueryDefinition, QueryParameter, WorkspaceOperation, WorkspaceOverview } from '@/lib/workspace-api'
import styles from './AnalystWorkspace.module.css'

const empty = (): DashboardDraft => ({ name: '新看板', description: '', columns: 2, parameters: [], cards: [] })
const definition = (value: DashboardDraft): DashboardDraft => ({ name: value.name, description: value.description, columns: value.columns, parameters: value.parameters, cards: value.cards })
type CardInfo = { chart: Asset<ChartDefinition>; query: Asset<QueryDefinition> }

export function DashboardWorkspace({ projectId, onDirtyChange }: { projectId: string; onDirtyChange?: (dirty: boolean) => void }) {
  const api = useMemo(() => workspaceApi(projectId), [projectId])
  const [overview, setOverview] = useState<WorkspaceOverview>({ queries: [], charts: [], dashboards: [], operations: [] })
  const [current, setCurrent] = useState<Asset<DashboardDraft> | null>(null)
  const [draft, setDraft] = useState<DashboardDraft>(empty)
  const [baseline, setBaseline] = useState(JSON.stringify(empty()))
  const [info, setInfo] = useState<Record<string, CardInfo>>({})
  const [selected, setSelected] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  const [batch, setBatch] = useState<DashboardBatch | null>(null)
  const [html, setHtml] = useState<Record<string, string>>({})
  const [pending, setPending] = useState<WorkspaceOperation | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [showDesign, setShowDesign] = useState(true)
  const alive = useRef(true)
  const draftRef = useRef(draft)
  draftRef.current = draft
  const dirty = JSON.stringify(draft) !== baseline
  const active = overview.operations.some(op => op.kind === 'dashboard' && isActive(op))
  const history = overview.operations.filter(op => op.kind === 'dashboard' && op.target_id === current?.id)
  const lastAttempt = history[0]
  const latestSuccessId = history.find(op => op.status === 'succeeded')?.id

  const reload = async () => { const next = await api.overview(); if (alive.current) setOverview(next); return next }
  useEffect(() => { alive.current = true; void reload().catch(e => setError(e.message)); return () => { alive.current = false } }, [api])
  useEffect(() => { onDirtyChange?.(dirty); return () => onDirtyChange?.(false) }, [dirty, onDirtyChange])
  useEffect(() => {
    if (!dirty) return
    const leave = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', leave)
    return () => window.removeEventListener('beforeunload', leave)
  }, [dirty])
  useEffect(() => {
    if (!active) return
    const timer = window.setInterval(() => void reload().catch(e => setError(e.message)), 1200)
    return () => window.clearInterval(timer)
  }, [api, active])
  useEffect(() => { if (current && latestSuccessId) void loadBatch(current.id).catch(e => setError(e.message)) }, [current?.id, latestSuccessId])

  const action = async (work: () => Promise<void>) => {
    setBusy(true); setError(''); setNotice('')
    try { await work() } catch (e) { if (alive.current) setError(e instanceof Error ? e.message : '看板操作未完成') }
    finally { if (alive.current) setBusy(false) }
  }
  const loadBatch = async (id: string, restoreValues = false) => {
    const operation = await api.dashboardBatch(id)
    const next = operation?.output as DashboardBatch | null
    const entries = next ? await Promise.all(next.cards.map(async card => [card.id, await api.dashboardCardHtml(operation!.id, card.id)] as const)) : []
    if (alive.current) {
      setBatch(next); setHtml(Object.fromEntries(entries))
      if (restoreValues && next) setValues(Object.fromEntries(Object.entries(next.parameters).map(([name, value]) => [name, String(value)])))
    }
    return next
  }
  const hydrate = async (cards: DashboardCard[]) => {
    const entries = await Promise.all(cards.map(async card => {
      const chart = await api.chart(card.chart_id, card.chart_revision)
      if (!chart.definition.query_id || !chart.definition.query_revision) throw new Error('图表缺少查询版本，请重新保存图表')
      const query = await api.query(chart.definition.query_id, chart.definition.query_revision)
      return [card.id, { chart, query }] as const
    }))
    if (alive.current) setInfo(Object.fromEntries(entries))
  }
  const choose = (asset: Asset<DashboardDraft>) => void action(async () => {
    if (dirty && !window.confirm('当前看板有未保存修改，仍要切换？')) return
    const next = definition(asset.definition)
    await hydrate(next.cards)
    setCurrent(asset); setDraft(next); setBaseline(JSON.stringify(next)); setValues({}); setBatch(null); setHtml({})
    setShowDesign(!(await loadBatch(asset.id, true)))
  })
  const add = () => void action(async () => {
    const chart = overview.charts.find(c => c.id === selected)
    if (!chart?.definition.query_id || !chart.definition.query_revision) throw new Error('请先选择已保存的图表')
    const query = await api.query(chart.definition.query_id, chart.definition.query_revision)
    const id = crypto.randomUUID().replaceAll('-', '')
    setInfo(previous => ({ ...previous, [id]: { chart, query } }))
    setDraft(previous => ({ ...previous, cards: [...previous.cards, { id, chart_id: chart.id, chart_revision: chart.revision, span: 1, parameter_mapping: {} }] }))
  })
  const mapParameter = (cardId: string, parameter: QueryParameter, name: string) => {
    setDraft(previous => {
      const parameters = [...previous.parameters]
      let publicName = name
      if (publicName === '__new__') {
        publicName = parameter.name
        let suffix = 2
        while (parameters.some(p => p.name === publicName)) publicName = `${parameter.name.slice(0, 35)}_${suffix++}`
        parameters.push({ ...parameter, name: publicName })
      }
      return { ...previous, parameters, cards: previous.cards.map(c => c.id === cardId ? { ...c, parameter_mapping: { ...c.parameter_mapping, [parameter.name]: publicName } } : c) }
    })
  }
  const move = (index: number, direction: number) => setDraft(previous => {
    const cards = [...previous.cards]
    ;[cards[index], cards[index + direction]] = [cards[index + direction], cards[index]]
    return { ...previous, cards }
  })
  const save = async () => {
    const submitted = definition(draftRef.current)
    if (current && JSON.stringify(submitted) === JSON.stringify(definition(current.definition))) return current
    const saved = await api.saveDashboard(submitted, current)
    setCurrent(saved); setBaseline(JSON.stringify(definition(saved.definition)))
    await reload()
    return saved
  }
  const refresh = () => void action(async () => {
    const saved = await save()
    const bound: Record<string, unknown> = {}
    for (const parameter of saved.definition.parameters) {
      const value = values[parameter.name] ?? ''
      if (!value) throw new Error(`请填写公共参数：${parameter.label}`)
      bound[parameter.name] = parameter.kind === 'number' ? Number(value) : value
    }
    let operation = await api.refreshDashboard(saved, bound)
    setPending(operation)
    try {
      while (isActive(operation)) {
        await new Promise(resolve => setTimeout(resolve, 350))
        if (!alive.current) return
        operation = await api.operation(operation.id)
        setPending(operation)
      }
      await reload()
      await loadBatch(saved.id)
      if (operation.status !== 'succeeded') throw new Error(operation.error || `刷新${operation.status}，保留原批次`)
      setShowDesign(false)
      setNotice('整批刷新成功。同一查询版本与参数只执行一次，原图表和查询版本保持可复用。')
    } finally { if (alive.current) setPending(null) }
  })
  const recommend = () => void action(async () => {
    const candidate = await api.dashboardLayout(draft.cards.map(c => ({ chart_id: c.chart_id, chart_revision: c.chart_revision })))
    setDraft(previous => ({ ...previous, columns: candidate.columns, cards: previous.cards.map((c, index) => ({ ...c, span: candidate.cards[index]?.span || c.span })) }))
    setNotice(candidate.reason + ' 建议已放入草稿，可继续调整后保存。')
  })

  return <div className={styles.workspace}>
    <header className={styles.header}><div><span className={styles.eyebrow}>项目工作区</span><h2>协作看板</h2><p>组合已保存的图表，明确参数，按批次刷新。</p></div><span className={styles.badge}>固定版本 · 手动刷新</span></header>
    {error && <div role="alert" className={styles.error}>{error}</div>}
    {notice && <div role="status" className={styles.notice}>{notice}</div>}
    <div className={styles.layout}><aside className={styles.assets} aria-label="已保存看板">
      <div className={styles.sectionHeading}><h3>项目看板</h3><button aria-label="新建看板" disabled={busy} onClick={() => {
        if (dirty && !window.confirm('放弃当前未保存的看板修改？')) return
        const next = empty(); setCurrent(null); setDraft(next); setBaseline(JSON.stringify(next)); setBatch(null); setHtml({}); setInfo({}); setValues({}); setShowDesign(true)
      }}><Plus size={15} /></button></div>
      {!overview.dashboards.length && <p className={styles.muted}>先在“查询与图表”保存图表，再组合成看板。</p>}
      {overview.dashboards.map(asset => <button className={current?.id === asset.id ? styles.selected : styles.asset} disabled={busy} key={asset.id} onClick={() => choose(asset)}><LayoutDashboard size={15} /><span>{asset.definition.name}<small>版本 {asset.revision}</small></span></button>)}
    </aside><div className={styles.editor}>
      <section className={styles.panel} aria-label="看板编辑器">
        <details open={showDesign} onToggle={event => setShowDesign(event.currentTarget.open)}><summary>编辑看板设计 {dirty ? '· 有未保存修改' : ''}</summary>
        <div className={styles.sectionHeading}><h3>看板设计 {current && <small>v{current.revision}</small>}</h3><span className={styles.muted}>{dirty ? '有未保存修改' : '已保存'}</span></div>
        <label className={styles.label}>看板名称<input value={draft.name} maxLength={80} onChange={e => setDraft(d => ({ ...d, name: e.target.value }))} /></label>
        <label className={styles.label}>用途说明<textarea rows={2} value={draft.description} maxLength={1200} onChange={e => setDraft(d => ({ ...d, description: e.target.value }))} /></label>
        <div className={styles.parameters}><label className={styles.label}>布局列数<select value={draft.columns} onChange={e => setDraft(d => ({ ...d, columns: Number(e.target.value) as 1 | 2 }))}><option value={1}>单列</option><option value={2}>双列</option></select></label><label className={styles.label}>添加已保存图表<select value={selected} onChange={e => setSelected(e.target.value)}><option value="">选择图表版本</option>{overview.charts.map(c => <option value={c.id} key={c.id}>{c.definition.name} · v{c.revision}</option>)}</select></label></div>
        <div className={styles.actions}><button disabled={busy || !selected || draft.cards.length >= 8} onClick={add}><Plus size={15} />添加图表</button><button disabled={busy || !draft.cards.length} onClick={recommend}><Sparkles size={15} />推荐布局</button><span className={styles.muted}>{draft.cards.length} / 8 张图表 · 布局建议不查询数据</span></div>
        <div className={styles.compositionGrid} style={{ gridTemplateColumns: `repeat(${draft.columns}, minmax(0, 1fr))` }}>
          {draft.cards.map((card, index) => <article className={styles.compositionCard} key={card.id} style={{ gridColumn: card.span === 2 ? '1 / -1' : undefined }} aria-label={`设计卡片 ${index + 1}`}>
            <h4>{info[card.id]?.chart.definition.name || '已保存图表'} <small>v{card.chart_revision}</small></h4>
            <p className={styles.muted}>固定查询 v{info[card.id]?.query.revision}；修改原图不会改变此卡片。</p>
            <div className={styles.actions}><button aria-label={`上移卡片 ${index + 1}`} disabled={busy || index === 0} onClick={() => move(index, -1)}><ArrowUp size={15} /></button><button aria-label={`下移卡片 ${index + 1}`} disabled={busy || index === draft.cards.length - 1} onClick={() => move(index, 1)}><ArrowDown size={15} /></button><button disabled={busy} onClick={() => setDraft(d => ({ ...d, cards: d.cards.map(c => c.id === card.id ? { ...c, span: c.span === 1 ? 2 : 1 } : c) }))}>{card.span === 2 ? '改为半行' : '占据整行'}</button><button aria-label={`移除卡片 ${index + 1}`} disabled={busy} onClick={() => setDraft(d => ({ ...d, cards: d.cards.filter(c => c.id !== card.id) }))}><Trash2 size={15} /></button></div>
            {info[card.id]?.query.definition.parameters.map(p => <label className={styles.label} key={p.name}>{p.label} → 公共参数<select value={card.parameter_mapping[p.name] || ''} onChange={e => mapParameter(card.id, p, e.target.value)}><option value="">请明确选择映射</option>{draft.parameters.filter(publicParameter => publicParameter.kind === p.kind).map(publicParameter => <option key={publicParameter.name} value={publicParameter.name}>{publicParameter.label} ({publicParameter.name})</option>)}<option value="__new__">创建独立公共参数</option></select></label>)}
          </article>)}
        </div>
        </details>
        {!!draft.parameters.length && <div className={styles.chartEditor}><h3>公共参数</h3><p className={styles.muted}>多个卡片可以明确映射到同一参数。参数值只影响本次刷新，不改写查询。</p><div className={styles.parameters}>{draft.parameters.map(p => <div key={p.name}><label className={styles.label}>{p.label} ({p.name}){p.kind === 'enum' ? <select value={values[p.name] || ''} onChange={e => setValues(v => ({ ...v, [p.name]: e.target.value }))}><option value="">请选择</option>{p.choices?.map(choice => <option key={choice}>{choice}</option>)}</select> : <input type={p.kind === 'date' ? 'date' : 'number'} step="any" value={values[p.name] || ''} onChange={e => setValues(v => ({ ...v, [p.name]: e.target.value }))} />}</label>{!draft.cards.some(c => Object.values(c.parameter_mapping).includes(p.name)) && <button onClick={() => setDraft(d => ({ ...d, parameters: d.parameters.filter(item => item.name !== p.name) }))}>移除未使用参数</button>}</div>)}</div></div>}
        <div className={styles.actions}><button disabled={busy || !draft.cards.length} onClick={() => void action(async () => { await save(); setNotice('看板设计已保存，尚未刷新数据。') })}><Save size={15} />保存看板</button><button className={styles.primary} disabled={busy || !draft.cards.length} onClick={refresh}><RefreshCw size={15} />保存并刷新看板</button>{pending && <button onClick={() => void api.cancel(pending.id).catch(e => setError(e.message))}>取消刷新</button>}<span role="status" className={styles.muted}>{busy ? '正在处理看板…' : ''}</span></div>
      </section>
      {batch && <section className={styles.panel} aria-label="已发布看板批次">
        <div className={styles.sectionHeading}><h3>{batch.name}</h3><span className={styles.badge}>完整成功批次 · 看板 v{batch.dashboard_revision}</span></div>
        <p className={styles.muted}>完成于 {new Date(batch.completed_at).toLocaleString()} · 参数 {JSON.stringify(batch.parameters)}。各查询的实际取数时间见卡片。</p>
        {lastAttempt && lastAttempt.status !== 'succeeded' && <p role="status" className={styles.notice}>最近刷新：{lastAttempt.status}。当前保留上次完整成功批次。{lastAttempt.error}</p>}
        {current && current.revision !== batch.dashboard_revision && <p className={styles.notice}>当前设计为 v{current.revision}，以下仍为 v{batch.dashboard_revision} 的成功批次；刷新成功后才替换。</p>}
        <div className={styles.compositionGrid} style={{ gridTemplateColumns: `repeat(${batch.columns}, minmax(0, 1fr))` }}>{batch.cards.map(card => <article key={card.id} className={styles.compositionCard} style={{ gridColumn: card.span === 2 ? '1 / -1' : undefined }}><h4>{card.name}</h4><p className={styles.muted}>查询 v{card.query_revision} · {new Date(card.queried_at).toLocaleString()}</p><iframe title={`看板图表 ${card.name}`} className={styles.chartFrame} style={card.kind === 'table' ? { height: Math.max(110, Math.min(430, 65 + card.row_count * 36)) } : undefined} sandbox="allow-scripts" srcDoc={html[card.id]} /></article>)}</div>
      </section>}
      {!!history.length && <details className={styles.panel}><summary>看板刷新历史</summary><div className={styles.history}>{history.map(op => <div key={op.id}><span>v{op.revision} · {op.status} · {new Date(op.created_at).toLocaleString()}</span>{isActive(op) && <button onClick={() => void action(async () => { await api.cancel(op.id); await reload() })}>取消</button>}{op.error && <small className={styles.error}>{op.error}</small>}</div>)}</div></details>}
    </div></div>
  </div>
}
