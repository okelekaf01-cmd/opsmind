'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { Code2, Play, Plus, Save, Sparkles, Table2 } from 'lucide-react'
import { workspaceApi, isActive } from '@/lib/workspace-api'
import type { Asset, ChartDefinition, ChartSpec, QueryDefinition, QueryDraft, Recommendation, ResultSnapshot, WorkspaceOperation, WorkspaceOverview } from '@/lib/workspace-api'
import styles from './AnalystWorkspace.module.css'

const emptyDraft = (): QueryDraft => ({ name: '新查询', objective: '', sql: '', parameters: [], summary: '', assumptions: [], author: 'analyst' })
const emptySpec: ChartSpec = { kind: 'table', x: null, y: null, color: '#3b82f6', decimals: 2 }
const asDraft = (definition: QueryDefinition): QueryDraft => ({ name: definition.name, objective: definition.objective, sql: definition.sql, parameters: definition.parameters, summary: definition.summary, assumptions: definition.assumptions, author: definition.author })
const show = (value: unknown) => value === null || value === undefined ? '—' : String(value)

export function AnalystWorkspace({ projectId, onDirtyChange }: { projectId: string; onDirtyChange?: (dirty: boolean) => void }) {
  const api = useMemo(() => workspaceApi(projectId), [projectId])
  const [overview, setOverview] = useState<WorkspaceOverview>({ queries: [], charts: [], dashboards: [], operations: [] })
  const [current, setCurrent] = useState<Asset<QueryDefinition> | null>(null)
  const [draft, setDraft] = useState<QueryDraft>(emptyDraft)
  const [baseline, setBaseline] = useState(JSON.stringify(emptyDraft()))
  const [parameters, setParameters] = useState<Record<string, string>>({})
  const [parameterJson, setParameterJson] = useState('[]')
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<ResultSnapshot | null>(null)
  const [recommendations, setRecommendations] = useState<Recommendation[]>([])
  const [chart, setChart] = useState<Asset<ChartDefinition> | null>(null)
  const [chartName, setChartName] = useState('查询图表')
  const [spec, setSpec] = useState<ChartSpec>(emptySpec)
  const [chartHtml, setChartHtml] = useState('')
  const [chartBaseline, setChartBaseline] = useState('')
  const [chartEdited, setChartEdited] = useState(false)
  const [proposal, setProposal] = useState<WorkspaceOperation | null>(null)
  const [pending, setPending] = useState<WorkspaceOperation | null>(null)
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [confirmSemantics, setConfirmSemantics] = useState(false)
  const [showSql, setShowSql] = useState(true)
  const alive = useRef(true)
  const draftRef = useRef(draft)
  const parameterRef = useRef(parameterJson)
  draftRef.current = draft
  parameterRef.current = parameterJson
  const dirty = JSON.stringify(draft) !== baseline || parameterJson !== JSON.stringify(draft.parameters, null, 2)
  const chartDirty = chartEdited && JSON.stringify({ name: chartName, result_id: result?.id, spec }) !== chartBaseline
  const unsaved = dirty || chartDirty
  const hasActive = overview.operations.some(isActive)

  useEffect(() => { onDirtyChange?.(unsaved); return () => onDirtyChange?.(false) }, [unsaved, onDirtyChange])

  const reload = async () => { const next = await api.overview(); if (alive.current) setOverview(next); return next }
  useEffect(() => {
    alive.current = true
    void reload().catch(problem => setError(String(problem.message || problem))).finally(() => setLoading(false))
    return () => { alive.current = false }
  }, [api])
  useEffect(() => {
    if (!unsaved) return
    const protect = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const protectLink = (event: MouseEvent) => {
      if ((event.target as Element).closest('a[href]') && !window.confirm('有未保存的查询或图表修改，仍要离开？')) {
        event.preventDefault(); event.stopPropagation()
      }
    }
    window.addEventListener('beforeunload', protect)
    document.addEventListener('click', protectLink, true)
    return () => { window.removeEventListener('beforeunload', protect); document.removeEventListener('click', protectLink, true) }
  }, [unsaved])
  useEffect(() => {
    if (!hasActive) return
    const timer = window.setInterval(() => { void reload().catch(problem => { if (alive.current) setError(problem.message) }) }, 1200)
    return () => window.clearInterval(timer)
  }, [api, hasActive])

  const action = async (work: () => Promise<void>) => {
    setBusy(true); setError(''); setNotice('')
    try { await work() } catch (problem) { if (alive.current) setError(problem instanceof Error ? problem.message : '操作未完成') }
    finally { if (alive.current) setBusy(false) }
  }
  const wait = async (accepted: WorkspaceOperation) => {
    let operation = accepted
    setPending(operation)
    while (isActive(operation)) {
      await new Promise(resolve => setTimeout(resolve, 350))
      if (!alive.current) throw new Error('页面已关闭；运行仍可从项目历史查看')
      operation = await api.operation(operation.id)
      setPending(operation)
    }
    setPending(null)
    await reload()
    if (!['succeeded', 'waiting_input'].includes(operation.status)) throw new Error(operation.error || `运行${operation.status}`)
    return operation
  }
  const useQuery = (asset: Asset<QueryDefinition>) => {
    const next = asDraft(asset.definition)
    setCurrent(asset); setDraft(next); setBaseline(JSON.stringify(next)); setParameterJson(JSON.stringify(next.parameters, null, 2))
    setShowSql(false)
    setChartEdited(false)
    setParameters({}); setConfirmSemantics(false); setProposal(null); setResult(null); setChart(null); setChartHtml(''); setRecommendations([])
  }
  const selectQuery = (asset: Asset<QueryDefinition>) => {
    if (unsaved && !window.confirm('当前查询或图表有未保存修改，仍要切换？')) return
    useQuery(asset)
  }
  const save = async () => {
    const submittedDraft = JSON.stringify(draftRef.current)
    const submittedParameters = parameterRef.current
    const declared = JSON.parse(submittedParameters)
    if (!Array.isArray(declared)) throw new Error('参数声明必须是数组')
    const payload = { ...draftRef.current, parameters: declared }
    if (current && JSON.stringify(payload) === JSON.stringify(asDraft(current.definition)) && !confirmSemantics) return current
    const saved = await api.saveQuery(payload, current, confirmSemantics)
    const next = asDraft(saved.definition)
    setCurrent(saved); setBaseline(JSON.stringify(next))
    setConfirmSemantics(false)
    if (JSON.stringify(draftRef.current) === submittedDraft && parameterRef.current === submittedParameters) {
      setDraft(next); setParameterJson(JSON.stringify(next.parameters, null, 2))
    }
    await reload()
    return saved
  }
  const run = () => action(async () => {
    if (chartDirty && !window.confirm('重新查询会离开当前未保存的图表配置，继续？')) return
    const saved = await save()
    const bound: Record<string, unknown> = {}
    for (const parameter of saved.definition.parameters) {
      const raw = parameters[parameter.name] ?? ''
      if (!raw) throw new Error(`请填写参数：${parameter.label}`)
      bound[parameter.name] = parameter.kind === 'number' ? Number(raw) : raw
    }
    const operation = await wait(await api.execute(saved, bound, crypto.randomUUID()))
    const snapshot = await api.result(operation.output!.result_id!)
    setResult(snapshot); setChart(null); setChartHtml(''); setRecommendations([]); setChartEdited(false)
    setNotice(snapshot.completeness === 'complete' ? '查询完成。可以核对结果，或生成图表建议。' : '当前结果被截断，仅供预览；请聚合或缩小范围后重跑。')
  })
  const ask = () => action(async () => {
    const before = JSON.stringify(draftRef.current)
    const operation = await wait(await api.propose(question, current))
    setProposal(operation)
    setNotice(before !== JSON.stringify(draftRef.current) ? '提案已到达。当前草稿有新修改，请审阅后再接受。' : '提案已生成，接受后才会修改查询。')
  })
  const apply = () => action(async () => {
    if (unsaved && !window.confirm('接受提案将替换当前未保存草稿，请先核对差异。继续？')) return
    const before = JSON.stringify(draftRef.current)
    const beforeParameters = parameterRef.current
    const saved = await api.apply(proposal!.output!.proposal_id!, current?.revision ?? null)
    if (before === JSON.stringify(draftRef.current) && beforeParameters === parameterRef.current) {
      useQuery(saved); setNotice('已接受为新的查询版本；请填写参数并运行。')
    } else {
      setCurrent(saved); setBaseline(JSON.stringify(asDraft(saved.definition))); setProposal(null)
      setNotice('提案已保存为新版本。你在等待期间的修改保留在草稿中，请核对后保存。')
    }
    await reload()
  })
  const loadChart = (asset: Asset<ChartDefinition>) => action(async () => {
    if (unsaved && !window.confirm('当前查询或图表有未保存修改，仍要切换？')) return
    const snapshot = await api.result(asset.definition.result_id)
    if (asset.definition.query_id) useQuery(await api.query(asset.definition.query_id, asset.definition.query_revision))
    setChart(asset); setChartName(asset.definition.name); setSpec(asset.definition.spec); setResult(snapshot); setChartHtml('')
    setChartEdited(false); setChartBaseline(JSON.stringify({ name: asset.definition.name, result_id: snapshot.id, spec: asset.definition.spec }))
    const rendered = overview.operations.find(op => op.kind === 'chart' && op.target_id === asset.id && op.revision === asset.revision && op.status === 'succeeded')
    if (rendered) setChartHtml(await api.chartHtml(rendered.id))
  })
  const saveChart = () => action(async () => {
    const submitted = { name: chartName, result_id: result!.id, spec }
    const saved = await api.saveChart(submitted, chart)
    setChart(saved)
    setChartBaseline(JSON.stringify(submitted))
    const rendered = await wait(await api.render(saved))
    setChartHtml(await api.chartHtml(rendered.id)); setNotice('图表已保存。此次渲染未重新查询数据。')
  })

  if (loading) return <p role="status">正在加载协作工作台…</p>
  return <div className={styles.workspace}>
    <header className={styles.header}><div><span className={styles.eyebrow}>项目工作区</span><h2>查询与图表</h2><p>让 AI 起草，让判断和修改留在你的手里。</p></div><span className={styles.badge}>只读数据源 · 手动刷新</span></header>
    {error && <div role="alert" className={styles.error}>{error}</div>}
    {notice && <div role="status" className={styles.notice}>{notice}</div>}
    <div className={styles.layout}>
      <aside className={styles.assets} aria-label="项目资产">
        <div className={styles.sectionHeading}><h3>已保存查询</h3><button disabled={busy} aria-label="新建查询" onClick={() => {
          if (unsaved && !window.confirm('放弃当前未保存修改？')) return
          const next = emptyDraft(); setCurrent(null); setDraft(next); setBaseline(JSON.stringify(next)); setParameterJson('[]'); setResult(null); setProposal(null); setShowSql(true); setChart(null); setChartHtml(''); setChartEdited(false); setRecommendations([])
        }}><Plus size={16} /></button></div>
        {!overview.queries.length && <p className={styles.muted}>从一个问题或一条 SQL 开始。</p>}
        {overview.queries.map(asset => <button className={current?.id === asset.id ? styles.selected : styles.asset} disabled={busy} key={asset.id} onClick={() => selectQuery(asset)}><Code2 size={15} /><span>{asset.definition.name}<small>版本 {asset.revision}</small></span></button>)}
        <h3>已保存图表</h3>
        {!overview.charts.length && <p className={styles.muted}>查询结果可以保存为独立图表。</p>}
        {overview.charts.map(asset => <button className={styles.asset} disabled={busy} key={asset.id} onClick={() => void loadChart(asset)}><Table2 size={15} /><span>{asset.definition.name}<small>版本 {asset.revision}</small></span></button>)}
      </aside>
      <div className={styles.editor}>
        <section className={styles.panel} aria-label="AI 查询提案">
          <label className={styles.label} htmlFor="analyst-question">这次想查看什么？</label>
          <div className={styles.ask}><textarea id="analyst-question" value={question} onChange={e => setQuestion(e.target.value)} placeholder="例如：比较最近三个月各渠道的收入，按月展示。" rows={2} /><button disabled={busy || !question.trim()} onClick={ask}><Sparkles size={15} />AI 起草 / 修改</button></div>
          {proposal?.output?.clarification && <p className={styles.notice}>需要确认：{proposal.output.clarification}　请补充到问题中再起草。</p>}
          {proposal?.output?.definition && <div className={styles.proposal}><strong>查询提案 · 尚未应用</strong><p>{proposal.output.definition.summary}</p><div className={styles.diff}><pre aria-label="当前 SQL">{draft.sql || '尚无 SQL'}</pre><pre aria-label="建议 SQL">{proposal.output.definition.sql}</pre></div><button disabled={busy} onClick={apply}>接受提案</button></div>}
        </section>
        <section className={styles.panel} aria-label="查询编辑器">
          <div className={styles.sectionHeading}><h3>查询草稿 {current && <small>v{current.revision}</small>}</h3><span className={styles.muted}>{dirty ? '有未保存修改' : current ? '已保存' : '新查询'}</span></div>
          <label className={styles.label}>查询名称<input value={draft.name} onChange={e => setDraft(d => ({ ...d, name: e.target.value }))} maxLength={80} /></label>
          <label className={styles.label}>业务口径<textarea rows={2} value={draft.summary} onChange={e => { setDraft(d => ({ ...d, summary: e.target.value })); setConfirmSemantics(false) }} placeholder="时间归属、过滤条件、统计粒度与分母…" /></label>
          {!!draft.assumptions.length && <div className={styles.notice}><strong>仍需核对的假设</strong><ul>{draft.assumptions.map((assumption, index) => <li key={index}>{assumption}</li>)}</ul></div>}
          <label className={styles.check}><input type="checkbox" checked={confirmSemantics} onChange={e => setConfirmSemantics(e.target.checked)} />我已核对本次保存的业务口径</label>
          <details open={showSql} onToggle={e => setShowSql(e.currentTarget.open)}><summary>查看或编辑 SQL</summary><label className={styles.label}>只读 SQL<textarea aria-label="只读 SQL" className={styles.sql} rows={8} spellCheck={false} value={draft.sql} onChange={e => { setDraft(d => ({ ...d, sql: e.target.value, author: 'analyst' })); setConfirmSemantics(false) }} placeholder="SELECT … FROM …" /></label></details>
          <details><summary>参数声明（可选）</summary><p className={styles.muted}>使用 :name 绑定日期、数字或枚举值。更改声明后先保存，以显示输入字段。</p><textarea className={styles.sql} rows={4} aria-label="参数声明 JSON" value={parameterJson} onChange={e => setParameterJson(e.target.value)} /></details>
          {!!draft.parameters.length && <div className={styles.parameters}>{draft.parameters.map(p => <label className={styles.label} key={p.name}>{p.label}{p.kind === 'enum' ? <select value={parameters[p.name] || ''} onChange={e => setParameters(v => ({ ...v, [p.name]: e.target.value }))}><option value="">请选择</option>{p.choices?.map(value => <option key={value}>{value}</option>)}</select> : <input type={p.kind === 'date' ? 'date' : 'number'} step="any" value={parameters[p.name] || ''} onChange={e => setParameters(v => ({ ...v, [p.name]: e.target.value }))} />}</label>)}</div>}
          <div className={styles.actions}><button disabled={busy || !draft.sql.trim()} onClick={() => void action(async () => { await save(); setNotice('查询版本已保存。') })}><Save size={15} />保存版本</button><button className={styles.primary} disabled={busy || !draft.sql.trim()} onClick={run}><Play size={15} />保存并运行</button>{pending && <button onClick={() => void api.cancel(pending.id).then(() => setNotice('已请求取消，等待执行器退出。')).catch(problem => setError(problem.message))}>取消运行</button>}<span role="status" className={styles.muted}>{busy ? pending ? `正在${({ query: '查询', proposal: '起草', chart: '渲染', dashboard: '刷新看板' })[pending.kind]}…` : '正在保存…' : ''}</span></div>
        </section>
        {result && <section className={styles.panel} aria-label="查询结果">
          <div className={styles.sectionHeading}><h3>结果 · {result.row_count} 行</h3><span className={styles.badge}>{result.completeness === 'complete' ? 'SQL 输出已完整取回' : '截断预览'}</span></div><p className={styles.muted}>查询 v{result.query_revision} · {new Date(result.queried_at).toLocaleString()} · {result.semantic_status === 'confirmed' ? '口径已确认' : '探索口径，尚未确认'}</p>
          <div className={styles.tableScroll}><table><thead><tr>{result.columns.map(c => <th key={c}>{c}</th>)}</tr></thead><tbody>{result.rows?.map((row, i) => <tr key={i}>{result.columns.map(c => <td key={c}>{show(row[c])}</td>)}</tr>)}</tbody></table>{!result.row_count && <p className={styles.muted}>没有符合条件的数据。</p>}</div>
          {result.row_count > 50 && <div className={styles.actions}><button disabled={busy || !result.offset} onClick={() => void action(async () => setResult(await api.result(result.id, Math.max(0, (result.offset || 0) - 50))))}>上一页</button><span className={styles.muted}>{(result.offset || 0) + 1}–{Math.min((result.offset || 0) + 50, result.row_count)}</span><button disabled={busy || (result.offset || 0) + 50 >= result.row_count} onClick={() => void action(async () => setResult(await api.result(result.id, (result.offset || 0) + 50)))}>下一页</button></div>}
          <details><summary>实际执行 SQL 与检查</summary><pre className={styles.sql}>{result.sql}</pre>{result.checks.map((check, i) => <p key={i}>{check.message || check.kind}</p>)}</details>
          <button disabled={busy || result.completeness !== 'complete'} onClick={() => void action(async () => setRecommendations(await api.recommend(result.id)))}><Sparkles size={15} />推荐图表</button>
          {!!recommendations.length && <div className={styles.recommendations}>{recommendations.map((item, i) => <button key={i} onClick={() => { if (chartDirty && !window.confirm('替换当前未保存的图表配置？')) return; setSpec(item.spec); setChart(null); setChartName(draft.name); setChartHtml(''); setChartEdited(true) }}><strong>{({ table: '表格', bar: '柱状图', line: '折线图' })[item.spec.kind]}</strong><small>{item.reason}</small></button>)}</div>}
          {result.completeness === 'complete' && <div className={styles.chartEditor}>
            <h3>图表配置 {chart && <small>v{chart.revision}</small>} {chartDirty && <small>· 有未保存修改</small>}</h3><div className={styles.parameters} onChange={() => setChartEdited(true)}>
              <label className={styles.label}>标题<input value={chartName} maxLength={80} onChange={e => setChartName(e.target.value)} /></label>
              <label className={styles.label}>类型<select value={spec.kind} onChange={e => setSpec(s => ({ ...s, kind: e.target.value as ChartSpec['kind'] }))}><option value="table">表格</option><option value="bar">柱状图</option><option value="line">折线图</option></select></label>
              {spec.kind !== 'table' && <><label className={styles.label}>维度<select value={spec.x || ''} onChange={e => setSpec(s => ({ ...s, x: e.target.value }))}><option value="">选择字段</option>{result.columns.map(c => <option key={c}>{c}</option>)}</select></label><label className={styles.label}>数值<select value={spec.y || ''} onChange={e => setSpec(s => ({ ...s, y: e.target.value }))}><option value="">选择字段</option>{result.columns.filter(c => ['number', 'decimal'].includes(result.types[c])).map(c => <option key={c}>{c}</option>)}</select></label><label className={styles.label}>颜色<input type="color" value={spec.color} onChange={e => setSpec(s => ({ ...s, color: e.target.value }))} /></label><label className={styles.label}>小数位<input type="number" min={0} max={8} value={spec.decimals} onChange={e => setSpec(s => ({ ...s, decimals: Number(e.target.value) }))} /></label></>}
            </div><button disabled={busy || !chartName.trim()} onClick={saveChart}><Save size={15} />保存并绘制</button><small className={styles.muted}>基于当前结果绘制。修改统计粒度或业务过滤，请先修改查询。</small>
          </div>}
          {chartHtml && <iframe className={styles.chartFrame} title="已保存图表" sandbox="allow-scripts" srcDoc={chartHtml} />}
        </section>}
        {!!overview.operations.length && <details className={styles.panel}><summary>运行历史与已保存结果</summary><div className={styles.history}>{overview.operations.map(op => <div key={op.id}><span>{({ query: '查询', proposal: '提案', chart: '图表', dashboard: '看板' })[op.kind]} {op.revision ? `v${op.revision}` : ''} · {op.status}</span>{op.output?.result_id && <button disabled={busy} onClick={() => void action(async () => { setResult(await api.result(op.output!.result_id!)); setChart(null); setChartHtml('') })}>打开结果</button>}{isActive(op) && <button onClick={() => void action(async () => { await api.cancel(op.id); await reload() })}>取消</button>}{op.error && <small className={styles.error}>{op.error}</small>}</div>)}</div></details>}
      </div>
    </div>
  </div>
}
