import type { AnalyticsWorkspaceClient, AnalyticsWorkspaceInitialData } from '../database/AnalyticsWorkspace'
import type { AnalyticsDashboard, AnalyticsRun, AnalyticsState, ComparisonWindow, RevenueDefinition, RevenueSnapshot } from '@/lib/api'
import type { DBSchemaTable } from '@/types'

export const PREVIEW_PROJECT_ID = 'landing-revenue-example'
export const PREVIEW_WINDOWS: ComparisonWindow[] = [
  { current_start: '2026-09-15', current_end: '2026-09-29', baseline_start: '2026-09-01', baseline_end: '2026-09-15', data_complete_through: '2026-09-28' },
  { current_start: '2026-10-15', current_end: '2026-10-29', baseline_start: '2026-10-01', baseline_end: '2026-10-15', data_complete_through: '2026-10-28' },
]
const DEFINITION: RevenueDefinition = {
  name: '收入变化复盘', orders_table: 'orders', order_id: 'order_id', order_date: 'paid_at', order_amount: 'amount',
  order_status: 'status', paid_status: 'paid', refunds_table: 'refunds', refund_id: 'refund_id', refund_order_id: 'order_id',
  refund_date: 'refunded_at', refund_amount: 'refund_amount', refund_status: null, completed_refund_status: null,
  dimension: 'channel', refund_attribution: 'refund_date', currency: 'CNY', timezone: 'Asia/Shanghai',
}
const TABLES: DBSchemaTable[] = [
  { table: 'orders', primary_keys: ['order_id'], sample_rows: [], columns: [
    { name: 'order_id', type: 'VARCHAR', nullable: false, is_primary: true },
    ...['paid_at', 'amount', 'status', 'channel'].map(name => ({ name, type: name === 'paid_at' ? 'TIMESTAMP' : name === 'amount' ? 'DECIMAL' : 'VARCHAR', nullable: false, is_primary: false })),
  ] },
  { table: 'refunds', primary_keys: ['refund_id'], sample_rows: [], columns: [
    { name: 'refund_id', type: 'VARCHAR', nullable: false, is_primary: true },
    ...['order_id', 'refunded_at', 'refund_amount'].map(name => ({ name, type: name === 'refunded_at' ? 'TIMESTAMP' : name === 'refund_amount' ? 'DECIMAL' : 'VARCHAR', nullable: false, is_primary: false })),
  ] },
]
const copy = <T,>(value: T): T => structuredClone(value)

// Curated snapshots, not a second analytics engine. Unsupported inputs fail
// explicitly instead of producing invented results or falling back to the API.
function snapshot(window: ComparisonWindow, id: string, investigation: boolean, parent?: string): RevenueSnapshot {
  const index = PREVIEW_WINDOWS.findIndex(value => Object.keys(value).every(key => value[key as keyof ComparisonWindow] === window[key as keyof ComparisonWindow]))
  if (index < 0) throw new Error('公开演示仅提供 9 月或 10 月的 1–14 日与 15–28 日案例。自定义期间请进入工作台。')
  const october = index === 1
  const baseline = october ? { gross: 140000, refunds: 10000, net: 130000 } : { gross: 128000, refunds: 8000, net: 120000 }
  const current = october ? { gross: 150000, refunds: 9600, net: 140400 } : { gross: 118000, refunds: 12400, net: 105600 }
  const net = current.net - baseline.net
  return {
    definition: copy(DEFINITION), definition_revision: 3, queried_at: '2026-10-21T02:30:00Z', parameters: copy(window),
    periods: {
      baseline: { ...baseline, start: window.baseline_start, end: window.baseline_end, data_state: 'complete', groups: [] },
      current: { ...current, start: window.current_start, end: window.current_end, data_state: 'complete', groups: [] },
    },
    changes: { gross: current.gross - baseline.gross, refunds: current.refunds - baseline.refunds, net, net_rate: net / baseline.net },
    contributions: (october ? [5200, 4000, 1200] : [-7200, -6000, -1200]).map((change, index) => ({ segment: ['搜索渠道', '直接访问', '合作渠道'][index], change })),
    ...(investigation ? {
      parent_refresh_id: parent,
      summary: october ? '本期净收入增加 ¥10,400；已支付金额增加 ¥10,000，退款减少 ¥400。' : '本期净收入减少 ¥14,400；已支付金额减少 ¥10,000，退款增加 ¥4,400。',
      hypotheses: [
        { hypothesis: '已支付金额与退款变化共同解释净收入差额', method: '支付差额减去退款差额，与净收入变化对账', status: 'supported' as const, value: net },
        { hypothesis: '营销投放变化导致收入波动', method: '缺少投放与活动数据，当前证据不能支持因果判断', status: 'inconclusive' as const, value: null },
      ],
    } : {}),
    checks: { semantic: 'confirmed', quality: { duplicate_orders: 0, invalid_amounts: 0, orphan_refunds: 0 }, calculation: 'reconciled', freshness: 'user_declared' },
    evidence: [{ tool: 'read_sql', sql: `WITH paid AS (\n  SELECT SUM(amount) AS total FROM orders\n  WHERE status = 'paid'\n    AND paid_at >= '${window.current_start}' AND paid_at < '${window.current_end}'\n), refunded AS (\n  SELECT SUM(r.refund_amount) AS total\n  FROM refunds r JOIN orders o ON r.order_id = o.order_id\n  WHERE o.status = 'paid'\n    AND r.refunded_at >= '${window.current_start}' AND r.refunded_at < '${window.current_end}'\n)\nSELECT paid.total - COALESCE(refunded.total, 0) AS net_revenue\nFROM paid CROSS JOIN refunded;`, data: [{ paid: current.gross, refunds: current.refunds, net_revenue: current.net }] }],
    evidence_id: `demo-evidence-${id}`,
    limitations: ['合成数据演示：此页面不查询数据库、不调用模型；检查状态与 SQL 结果均为预置案例。', '数据完整截至由用户声明；金额贡献不等于业务因果。'],
  }
}

export function createAnalysisPreview(): { client: AnalyticsWorkspaceClient; initialData: AnalyticsWorkspaceInitialData } {
  const dashboard: AnalyticsDashboard = { id: 'demo-revenue', revision: 3, definition: copy(DEFINITION), confirmed_at: '2026-09-29T02:00:00Z', latest_successful: 'demo-refresh' }
  const first: AnalyticsRun = { id: 'demo-refresh', dashboard_id: dashboard.id, revision: 3, operation: 'refresh', status: 'succeeded', parameters: copy(PREVIEW_WINDOWS[0]), result: snapshot(PREVIEW_WINDOWS[0], 'refresh', false), error: null, created_at: '2026-10-21T02:30:00Z', session_id: null }
  const prior: AnalyticsRun = { ...copy(first), id: 'demo-prior-refresh', result: snapshot(PREVIEW_WINDOWS[0], 'prior-refresh', false), created_at: '2026-10-20T02:30:00Z' }
  const previous: AnalyticsRun = { ...copy(first), id: 'demo-investigation', operation: 'investigate', result: snapshot(PREVIEW_WINDOWS[0], 'investigation', true, prior.id), created_at: '2026-10-20T02:31:00Z' }
  const state: AnalyticsState = { dashboards: [dashboard], runs: [first, previous, prior], playbooks: [{ id: 'demo-playbook', dashboard_id: dashboard.id, revision: 3, name: '收入变化复盘', parent_id: previous.id }] }
  let sequence = 0
  const project = (id: string) => { if (id !== PREVIEW_PROJECT_ID) throw new Error('演示只能访问当前合成项目。') }
  const savedRun = (id: string) => {
    const run = state.runs.find(item => item.id === id)
    if (!run) throw new Error('演示运行不存在。')
    return run
  }
  const checkDashboard = (id: string) => { if (id !== dashboard.id) throw new Error('演示看板不存在。') }
  const createRun = (operation: AnalyticsRun['operation'], window: ComparisonWindow, parent?: string) => {
    const id = `demo-${operation}-${++sequence}`
    const result = snapshot(window, id, operation !== 'refresh', parent)
    const run: AnalyticsRun = { ...copy(first), id, operation, parameters: copy(window), result, created_at: new Date(Date.UTC(2026, 9, 21, 2, 30, sequence)).toISOString() }
    state.runs.unshift(run); dashboard.latest_successful = id
    return copy(run)
  }
  const client: AnalyticsWorkspaceClient = {
    async getAnalytics(id) { project(id); return copy(state) },
    async getDataProjectSchema(id) { project(id); return { dialect: 'duckdb', table_count: TABLES.length, table_names: TABLES.map(item => item.table), tables: copy(TABLES) } },
    async getAnalyticsRun(id, runId) { project(id); return copy(savedRun(runId)) },
    async saveAnalyticsDashboard(id) { project(id); throw new Error('公开演示使用固定收入口径；自定义或新增看板请进入工作台。') },
    async confirmAnalyticsDashboard(id, value) { project(id); checkDashboard(value.id); if (value.revision !== dashboard.revision) throw new Error('口径版本不匹配。'); return copy(dashboard) },
    async startAnalyticsRefresh(id, dashboardId, window) { project(id); checkDashboard(dashboardId); return createRun('refresh', window) },
    async startAnalyticsInvestigation(id, dashboardId, refreshId) {
      project(id); checkDashboard(dashboardId)
      const source = savedRun(refreshId)
      if (source.operation === 'investigate') throw new Error('请选择刷新或重跑的结果。')
      return createRun('investigate', source.parameters, source.id)
    },
    async cancelAnalyticsRun(id, runId) { project(id); savedRun(runId); return { accepted: false } },
    async saveAnalysisPlaybook(id, runId, name) {
      project(id); const source = savedRun(runId)
      if (source.operation === 'refresh' || !name.trim()) throw new Error('请先完成调查并填写方法名称。')
      const playbook = { id: `demo-playbook-${++sequence}`, dashboard_id: dashboard.id, revision: 3, name: name.trim(), parent_id: source.id }
      state.playbooks.unshift(playbook); return copy(playbook)
    },
    async rerunAnalysisPlaybook(id, playbookId, window) {
      project(id)
      const playbook = state.playbooks.find(item => item.id === playbookId)
      if (!playbook) throw new Error('演示方法不存在。')
      return createRun('rerun', window, playbook.parent_id)
    },
  }
  return { client, get initialData() { return { analytics: copy(state), tables: copy(TABLES) } } }
}
