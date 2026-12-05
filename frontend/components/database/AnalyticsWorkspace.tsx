'use client'

import { FormEvent, useEffect, useState } from 'react'
import { ArrowDownRight, Check, ChevronRight, FileSearch, LoaderCircle, Plus, RefreshCw, Square } from 'lucide-react'
import {
  cancelAnalyticsRun, confirmAnalyticsDashboard, getAnalytics, getAnalyticsRun, getDataProjectSchema,
  rerunAnalysisPlaybook, saveAnalysisPlaybook, saveAnalyticsDashboard, startAnalyticsInvestigation, startAnalyticsRefresh,
} from '@/lib/api'
import type { AnalyticsDashboard, AnalyticsRun, AnalyticsState, ComparisonWindow, RevenueDefinition, RevenueSnapshot } from '@/lib/api'
import type { DBSchemaTable } from '@/types'
import styles from './AnalyticsWorkspace.module.css'

const EMPTY: AnalyticsState = { dashboards: [], runs: [], playbooks: [] }
const DRAFT: RevenueDefinition = {
  name: '收入看板', orders_table: '', order_id: '', order_date: '', order_amount: '', order_status: '', paid_status: 'paid',
  refunds_table: '', refund_id: '', refund_order_id: '', refund_date: '', refund_amount: '', refund_status: null,
  completed_refund_status: null, dimension: null, refund_attribution: 'refund_date', currency: 'CNY', timezone: 'Asia/Shanghai',
}
const STATUS: Record<AnalyticsRun['status'], string> = {
  pending: '等待运行', running: '正在检查与计算', finalizing: '正在保存证据', succeeded: '成功', failed: '失败',
  cancelled: '已取消', timed_out: '超时', interrupted: '已中断',
}
const OPERATION = { refresh: '刷新看板', investigate: '变化调查', rerun: '方法重跑' }
const active = (run: AnalyticsRun) => ['pending', 'running', 'finalizing'].includes(run.status)
function initialWindow(): ComparisonWindow {
  const day = (offset: number) => {
    const value = new Date(); value.setDate(value.getDate() + offset)
    return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`
  }
  return { current_start: day(-7), current_end: day(0), baseline_start: day(-14), baseline_end: day(-7), data_complete_through: day(-1) }
}
const money = (amount: number | null, currency: string) => amount === null ? '暂无数据' : new Intl.NumberFormat('zh-CN', { style: 'currency', currency, maximumFractionDigits: 2 }).format(amount)
const change = (amount: number | null, currency: string) => amount === null ? '无法比较' : `${amount > 0 ? '+' : ''}${money(amount, currency)}`
const timestamp = (value: string, timeZone?: string) => new Date(value).toLocaleString('zh-CN', timeZone ? { timeZone } : undefined)

// The live workspace and public product preview share the same UI. A supplied
// client must implement every operation; there is no fallback to live requests.
const LIVE_CLIENT = {
  getAnalytics, getDataProjectSchema, getAnalyticsRun, saveAnalyticsDashboard,
  confirmAnalyticsDashboard, startAnalyticsRefresh, startAnalyticsInvestigation,
  cancelAnalyticsRun, saveAnalysisPlaybook, rerunAnalysisPlaybook,
}
export type AnalyticsWorkspaceClient = typeof LIVE_CLIENT
export interface AnalyticsWorkspaceInitialData { analytics: AnalyticsState; tables: DBSchemaTable[] }

export function AnalyticsWorkspace({ projectId, client = LIVE_CLIENT, initialData, displayTimeZone }: {
  projectId: string
  client?: AnalyticsWorkspaceClient
  initialData?: AnalyticsWorkspaceInitialData
  displayTimeZone?: string
}) {
  const [state, setState] = useState<AnalyticsState>(() => initialData?.analytics ?? EMPTY)
  const [tables, setTables] = useState<DBSchemaTable[]>(() => initialData?.tables ?? [])
  const [selected, setSelected] = useState(() => initialData?.analytics.dashboards[0]?.id ?? '')
  const [selectedRun, setSelectedRun] = useState('')
  const [historical, setHistorical] = useState<AnalyticsRun | null>(null)
  const [draft, setDraft] = useState<RevenueDefinition>(DRAFT)
  const [editing, setEditing] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [acknowledged, setAcknowledged] = useState(false)
  const [window, setWindow] = useState<ComparisonWindow>(() => {
    const saved = initialData?.analytics.runs.find(run => run.id === initialData.analytics.dashboards[0]?.latest_successful)
    return saved?.parameters ?? initialWindow()
  })
  const [playbookName, setPlaybookName] = useState('收入变化调查')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(!initialData)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const dashboard = state.dashboards.find(item => item.id === selected)
  const runs = state.runs.filter(item => item.dashboard_id === selected)
  const latest = runs.find(item => active(item))
  const displayedId = selectedRun || dashboard?.latest_successful || ''
  const displayed = runs.find(item => item.id === displayedId) || (historical?.id === displayedId ? historical : null)
  const snapshot = displayed?.result || (displayed && active(displayed) ? runs.find(item => item.id === dashboard?.latest_successful)?.result : null)
  const refreshId = displayed?.operation === 'refresh' || displayed?.operation === 'rerun' ? displayed.id : displayed?.result?.parent_refresh_id
  const investigating = (displayed?.operation === 'investigate' || displayed?.operation === 'rerun') && displayed.status === 'succeeded'

  useEffect(() => {
    let disposed = false
    void Promise.allSettled([client.getAnalytics(projectId), client.getDataProjectSchema(projectId)]).then(([analytics, schema]) => {
      if (disposed) return
      if (analytics.status === 'fulfilled') {
        setState(analytics.value); setSelected(analytics.value.dashboards[0]?.id || '')
        const saved = analytics.value.runs.find(run => run.id === analytics.value.dashboards[0]?.latest_successful)
        if (saved) setWindow(saved.parameters)
        if (!analytics.value.dashboards.length) setEditing(true)
      } else setError(analytics.reason instanceof Error ? analytics.reason.message : '加载看板失败')
      if (schema.status === 'fulfilled') setTables(schema.value.tables)
      else setError(schema.reason instanceof Error ? schema.reason.message : '读取表结构失败')
      setLoading(false)
    })
    return () => { disposed = true }
  }, [projectId, client])

  const hasActive = state.runs.some(active)
  useEffect(() => {
    if (!hasActive) return
    let disposed = false, pending = false
    const timer = setInterval(() => {
      if (pending) return
      pending = true
      void client.getAnalytics(projectId).then(next => { if (!disposed) setState(next) })
        .catch(problem => { if (!disposed) setError(problem instanceof Error ? problem.message : '读取运行状态失败') })
        .finally(() => { pending = false })
    }, 1200)
    return () => { disposed = true; clearInterval(timer) }
  }, [projectId, hasActive, client])

  useEffect(() => {
    if (!displayedId || state.runs.some(run => run.id === displayedId)) return
    let disposed = false
    void client.getAnalyticsRun(projectId, displayedId).then(run => { if (!disposed) setHistorical(run) })
      .catch(problem => { if (!disposed) setError(problem instanceof Error ? problem.message : '读取历史快照失败') })
    return () => { disposed = true }
  }, [projectId, displayedId, state.runs, client])

  async function action(work: () => Promise<unknown>) {
    setBusy(true); setError(null); setNotice(null)
    try { await work(); setState(await client.getAnalytics(projectId)) }
    catch (problem) { setError(problem instanceof Error ? problem.message : '操作失败，请重试') }
    finally { setBusy(false) }
  }
  async function save(event: FormEvent) {
    event.preventDefault()
    await action(async () => {
      const body = Object.fromEntries(Object.keys(DRAFT).map(key => [key, draft[key as keyof RevenueDefinition]])) as unknown as RevenueDefinition
      const saved = await client.saveAnalyticsDashboard(projectId, body, editingId ? state.dashboards.find(item => item.id === editingId) : undefined)
      setSelected(saved.id); setSelectedRun(''); setEditing(false); setAcknowledged(false)
      setNotice('草稿已保存。核对下面的业务口径后，确认并开始刷新。')
    })
  }
  const edit = (value?: AnalyticsDashboard) => {
    setDraft(value ? { ...value.definition } : { ...DRAFT }); setEditingId(value?.id || null)
    setEditing(true); setAcknowledged(false); setError(null)
  }
  const columns = (table: string) => tables.find(item => item.table === table)?.columns || []
  const field = (label: string, key: keyof RevenueDefinition, table: string, optional = false) => <label className={styles.field}>
    <span>{label}</span><select required={!optional} value={String(draft[key] || '')} onChange={event => setDraft(value => ({ ...value, [key]: event.target.value || null, ...(key === 'refund_status' && !event.target.value ? { completed_refund_status: null } : {}) }))}>
      <option value="">{optional ? '不使用' : '选择真实字段'}</option>{columns(table).map(column => <option key={column.name} value={column.name}>{column.name} · {column.type}</option>)}
    </select>
  </label>

  if (loading) return <div className={styles.loading}><LoaderCircle size={18} className="animate-spin" />正在读取指标与表结构…</div>
  return <div className={styles.workspace}>
    <div data-analytics-section="title" className={styles.title}><div><span className={styles.eyebrow}>ANALYTICS WORKSPACE / 01</span><h2>让每次判断都有依据</h2><p>确认指标口径，保存比较结果，再用证据检验变化。</p></div><button onClick={() => edit()} disabled={busy || !!latest}><Plus size={15} />新建看板</button></div>
    {error && <div role="alert" className={styles.error}>{error}</div>}
    {notice && <div role="status" className={styles.notice}>{notice}</div>}
    {state.dashboards.length > 0 && <div data-analytics-section="toolbar" className={styles.toolbar}><label>已保存看板<select aria-label="选择看板" value={selected} onChange={event => { setSelected(event.target.value); setSelectedRun(''); setEditing(false); setAcknowledged(false) }}>{state.dashboards.map(item => <option key={item.id} value={item.id}>{item.definition.name} · v{item.revision}{item.confirmed_at ? '' : ' · 待确认'}</option>)}</select></label><button onClick={() => dashboard && edit(dashboard)} disabled={busy || !!latest}>编辑口径</button></div>}

    {editing && <form data-analytics-section="mapping" onSubmit={save} className={styles.panel}>
      <div className={styles.panelHeading}><span className={styles.step}>01</span><div><h3>{editingId ? '保存新的口径版本' : '从真实表结构定义收入'}</h3><p>一行一笔订单、一行一笔退款。金额须为同一币种；日期字段须已按所选业务时区对齐。</p></div></div>
      <div className={styles.formGrid}><label className={styles.field}><span>看板名称</span><input required maxLength={80} value={draft.name} onChange={event => setDraft(value => ({ ...value, name: event.target.value }))} /></label><label className={styles.field}><span>币种</span><select value={draft.currency} onChange={event => setDraft(value => ({ ...value, currency: event.target.value as RevenueDefinition['currency'] }))}>{['CNY','USD','EUR','GBP','JPY'].map(value => <option key={value}>{value}</option>)}</select></label><label className={styles.field}><span>业务日期时区</span><select value={draft.timezone} onChange={event => setDraft(value => ({ ...value, timezone: event.target.value as RevenueDefinition['timezone'] }))}><option>Asia/Shanghai</option><option>UTC</option></select></label></div>
      <div className={styles.mappingGrid}><fieldset><legend>已支付订单</legend><label className={styles.field}><span>订单表</span><select required value={draft.orders_table} onChange={event => setDraft(value => ({ ...value, orders_table: event.target.value, order_id: '', order_date: '', order_amount: '', order_status: '', dimension: null }))}><option value="">选择订单表</option>{tables.map(table => <option key={table.table}>{table.table}</option>)}</select></label>{field('订单唯一键', 'order_id', draft.orders_table)}{field('支付日期', 'order_date', draft.orders_table)}{field('已支付订单金额', 'order_amount', draft.orders_table)}{field('订单状态字段', 'order_status', draft.orders_table)}<label className={styles.field}><span>已支付状态值</span><input required maxLength={64} value={draft.paid_status} onChange={event => setDraft(value => ({ ...value, paid_status: event.target.value }))} /></label>{field('下钻维度（渠道 / 商品分类等）', 'dimension', draft.orders_table, true)}</fieldset>
        <fieldset><legend>退款记录</legend><label className={styles.field}><span>退款表</span><select required value={draft.refunds_table} onChange={event => setDraft(value => ({ ...value, refunds_table: event.target.value, refund_id: '', refund_order_id: '', refund_date: '', refund_amount: '', refund_status: null, completed_refund_status: null }))}><option value="">选择退款表</option>{tables.map(table => <option key={table.table}>{table.table}</option>)}</select></label>{field('退款唯一键', 'refund_id', draft.refunds_table)}{field('关联订单键', 'refund_order_id', draft.refunds_table)}{field('退款完成日期', 'refund_date', draft.refunds_table)}{field('退款金额（正数）', 'refund_amount', draft.refunds_table)}{field('退款状态字段（可选）', 'refund_status', draft.refunds_table, true)}{draft.refund_status && <label className={styles.field}><span>退款完成状态值</span><input required maxLength={64} value={draft.completed_refund_status || ''} onChange={event => setDraft(value => ({ ...value, completed_refund_status: event.target.value }))} /></label>}</fieldset></div>
      <label className={styles.field}><span>退款归属期间</span><select value={draft.refund_attribution} onChange={event => setDraft(value => ({ ...value, refund_attribution: event.target.value as RevenueDefinition['refund_attribution'] }))}><option value="refund_date">退款发生期：跨月退款计入退款完成的月份</option><option value="order_date">原订单期：退款回溯扣减原支付期间，截至声明日期</option></select></label>
      <p className={styles.hint}>{draft.refund_status ? '仅统计指定完成状态的退款。' : '未指定退款状态时，退款表中的每一行都视为已完成退款，请核对。'}税费、运费及折扣按所选金额字段的既有口径纳入。首版不自动转换时区、不计算多币种、不处理部分支付或重复订单快照。</p>
      <div className={styles.actions}><button className={styles.primary} disabled={busy || !tables.length}>{busy ? '正在检查字段…' : '检查字段并保存草稿'}<ChevronRight size={14} /></button>{dashboard && <button type="button" onClick={() => setEditing(false)}>取消编辑</button>}</div>
    </form>}

    {dashboard && !editing && <>
      <section data-analytics-section="definition" className={styles.definition}><div><span className={styles.eyebrow}>指标口径 · v{dashboard.revision}</span><h3>净收入 = 已支付订单金额 − 退款金额</h3><p>{dashboard.definition.orders_table}.{dashboard.definition.order_amount} · 状态 {dashboard.definition.paid_status}；退款{dashboard.definition.refund_attribution === 'refund_date' ? '计入退款完成期' : '回溯原支付期'} · {dashboard.definition.currency} · {dashboard.definition.timezone}</p></div><span className={dashboard.confirmed_at ? styles.confirmed : styles.pending}>{dashboard.confirmed_at ? <><Check size={13} />已确认</> : '待确认'}</span>
        {!dashboard.confirmed_at && <div className={styles.confirmation}><label><input type="checkbox" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} />我已核对订单 / 退款粒度、完成状态、币种及日期时区，确认此口径用于比较。</label><button className={styles.primary} disabled={busy || !acknowledged} onClick={() => void action(async () => { await client.confirmAnalyticsDashboard(projectId, dashboard); setNotice('口径已确认，可以选择期间并刷新。') })}>确认 v{dashboard.revision} 口径</button></div>}
      </section>
      <section data-analytics-section="comparison" className={styles.panel}>
        <div className={styles.panelHeading}><span className={styles.step}>02</span><div><h3>比较等长期间</h3><p>开始日包含，结束日不含。完整截至是你的数据声明，每次刷新都会保存下来。</p></div></div>
        <div className={styles.dates}>{([['current_start','当前开始'],['current_end','当前结束（不含）'],['baseline_start','基线开始'],['baseline_end','基线结束（不含）'],['data_complete_through','数据完整截至']] as const).map(([key,label]) => <label className={styles.field} key={key}><span>{label}</span><input type="date" required value={window[key]} onChange={event => setWindow(value => ({ ...value, [key]: event.target.value }))} /></label>)}</div>
        <div className={styles.actions}><button className={styles.primary} disabled={busy || !!latest || !dashboard.confirmed_at} onClick={() => void action(async () => { const run = await client.startAnalyticsRefresh(projectId, dashboard.id, window); setSelectedRun(''); setNotice(`刷新已提交。运行 ${run.id.slice(0,8)}，结果保存后会自动更新。`) })}><RefreshCw size={14} />手动刷新</button>{latest && <><span className={styles.running}><LoaderCircle size={14} className="animate-spin" />{STATUS[latest.status]}</span><button disabled={busy || latest.status === 'finalizing'} onClick={() => void action(async () => { await client.cancelAnalyticsRun(projectId, latest.id); setNotice('已请求停止运行，正在等待终止结果。') })}><Square size={12} />停止</button></>}</div>
      </section>
      {runs[0]?.error && <div className={styles.error}>最近一次{runs[0].operation === 'refresh' ? '刷新' : '调查'}{STATUS[runs[0].status]}：{runs[0].error}。下方仍展示已保存的结果。</div>}
      {snapshot ? <>
        <div className={styles.snapshotHeading}><div><span className={styles.eyebrow}>{displayed && active(displayed) ? '运行中 · 上次成功快照' : selectedRun ? '已选择运行结果' : '最近成功快照'}</span><p>口径 v{snapshot.definition_revision} · 查询于 {timestamp(snapshot.queried_at, displayTimeZone)} · 数据声明截至 {snapshot.parameters.data_complete_through}</p></div>{selectedRun && <button onClick={() => setSelectedRun('')}>回到最近成功结果</button>}</div>
        {snapshot.definition_revision !== dashboard.revision && <div className={styles.notice}>这份结果使用历史口径 v{snapshot.definition_revision}。当前看板是 v{dashboard.revision}，请勿混合比较。</div>}
        <div data-analytics-section="metrics" className={styles.metrics}>{([['net','净收入'],['gross','已支付金额'],['refunds','退款金额']] as const).map(([key,label]) => <article key={key} className={key === 'net' ? styles.mainMetric : styles.metric}><span>{label}</span><strong>{money(snapshot.periods.current[key], snapshot.definition.currency)}</strong><div>基线 {money(snapshot.periods.baseline[key], snapshot.definition.currency)}<b>{change(snapshot.changes[key], snapshot.definition.currency)}</b></div>{key === 'net' && <small>{snapshot.changes.net_rate === null ? '基线为零或缺少数据，变化率不可用' : `变化率 ${(snapshot.changes.net_rate * 100).toFixed(1)}%`}</small>}</article>)}</div>
        <div data-analytics-section="analysis" className={styles.resultGrid}><section className={styles.panel}><div className={styles.panelHeading}><ArrowDownRight size={17} /><div><h3>维度贡献</h3><p>各维度的净收入差额相加，与总变化对账。</p></div></div><Contribution snapshot={snapshot} /></section><section className={styles.panel}><div className={styles.panelHeading}><span className={styles.step}>03</span><div><h3>调查变化</h3><p>用同一份快照检验假设，区分金额贡献与业务原因。</p></div></div>{investigating ? <><p className={styles.summary}>{snapshot.summary}</p><div className={styles.hypotheses}>{snapshot.hypotheses?.map(item => <article key={item.hypothesis}><span className={item.status === 'supported' ? styles.supported : item.status === 'refuted' ? styles.refuted : styles.pending}>{({supported:'支持',refuted:'不支持',inconclusive:'证据不足'})[item.status]}</span><h4>{item.hypothesis}</h4><p>{item.method}{item.value === null ? '' : `；差额 ${change(item.value,snapshot.definition.currency)}`}</p></article>)}</div><div className={styles.saveMethod}><label className={styles.field}><span>保存为分析方法</span><input maxLength={80} value={playbookName} onChange={event => setPlaybookName(event.target.value)} /></label><button disabled={busy || !playbookName.trim()} onClick={() => void action(async () => { await client.saveAnalysisPlaybook(projectId, displayed!.id, playbookName); setNotice('分析方法已保存，可在新期间重跑。') })}>保存方法</button></div></> : <><p className={styles.summary}>已支付金额和退款金额能解释算术变化；活动、投放或用户行为的因果结论需要额外证据。</p><button className={styles.primary} disabled={busy || !!latest || !refreshId} onClick={() => void action(async () => { const run = await client.startAnalyticsInvestigation(projectId, dashboard.id, refreshId!); setSelectedRun(run.id) })}><FileSearch size={14} />调查这次变化</button></>}</section></div>
        <details data-analytics-section="evidence" className={styles.evidence}><summary>口径、质量检查与查询证据 <span>{snapshot.evidence_id.slice(0,8)}</span></summary><div className={styles.evidenceBody}><p>当前期间 {snapshot.periods.current.start} → {snapshot.periods.current.end}（不含）；基线 {snapshot.periods.baseline.start} → {snapshot.periods.baseline.end}（不含）。</p><p>口径已确认；重复键、缺失日期 / 金额、负金额及退款关联检查通过；分组汇总和独立总额已对账。数据完整性来自用户声明。</p>{snapshot.limitations.map(item => <p key={item}>{item}</p>)}<details><summary>查看完整字段映射</summary><pre>{JSON.stringify(snapshot.definition,null,2)}</pre></details>{snapshot.evidence.map((item,index) => <details key={index}><summary>{index + 1}. {item.sql ? '只读 SQL 与聚合结果' : '表结构证据'}</summary>{item.sql && <pre>{item.sql}</pre>}<pre>{JSON.stringify(item.data,null,2)}</pre></details>)}</div></details>
      </> : <div className={styles.empty}><FileSearch size={27} /><h3>{displayed ? STATUS[displayed.status] : '等待第一份可核验的结果'}</h3><p>{displayed?.error || '确认口径并刷新后，净收入、维度贡献和查询证据会保存在这里。'}</p>{selectedRun && <button onClick={() => setSelectedRun('')}>回到最近成功结果</button>}</div>}
      <div data-analytics-section="history" className={styles.resultGrid}><section className={styles.panel}><div className={styles.panelHeading}><span className={styles.step}>04</span><div><h3>可重跑的方法</h3><p>绑定保存时的口径版本，使用上方期间重新取数。</p></div></div>{state.playbooks.filter(item => item.dashboard_id === selected).length ? state.playbooks.filter(item => item.dashboard_id === selected).map(item => <div className={styles.historyRow} key={item.id}><div><strong>{item.name}</strong><small>口径 v{item.revision} · 原调查 {item.parent_id.slice(0,8)}</small></div><button disabled={busy || !!latest} onClick={() => void action(async () => { const run = await client.rerunAnalysisPlaybook(projectId,item.id,window); setSelectedRun(run.id) })}><RefreshCw size={12} />重跑</button></div>) : <p className={styles.hint}>完成一次调查后，可保存其方法。重跑会新建结果，保留原始证据。</p>}</section><section className={styles.panel}><div className={styles.panelHeading}><div><h3>运行历史</h3><p>项目最近 50 次运行中的本看板记录。</p></div></div>{runs.map(item => <button className={`${styles.historyRow} ${styles.historyButton}`} key={item.id} onClick={() => { setSelectedRun(item.id); setWindow(item.parameters) }}><div><strong>{OPERATION[item.operation]} <span>v{item.revision}</span></strong><small>{timestamp(item.created_at, displayTimeZone)}</small></div><span className={item.status === 'succeeded' ? styles.confirmed : item.error ? styles.failed : styles.pending}>{STATUS[item.status]}</span></button>)}{!runs.length && <p className={styles.hint}>还没有运行记录。</p>}</section></div>
    </>}
  </div>
}

function Contribution({ snapshot }: { snapshot: RevenueSnapshot }) {
  if (snapshot.changes.net === null) return <p className={styles.hint}>比较期间缺少数据，暂不展示贡献，避免把缺失当作零。</p>
  const max = Math.max(...snapshot.contributions.map(item => Math.abs(item.change)), 1)
  return <div className={styles.contributions}>{[...snapshot.contributions].sort((a,b) => Math.abs(b.change)-Math.abs(a.change)).map(item => <div key={item.segment}><span>{item.segment}</span><div className={styles.barTrack}><i style={{ width: `${Math.abs(item.change) / max * 100}%`, background: item.change < 0 ? 'var(--error)' : 'var(--brand)' }} /></div><b>{change(item.change,snapshot.definition.currency)}</b></div>)}<p>总变化 <strong>{change(snapshot.changes.net,snapshot.definition.currency)}</strong> · 已对账</p></div>
}
