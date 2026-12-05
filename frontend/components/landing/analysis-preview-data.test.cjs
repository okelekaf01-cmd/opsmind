const { test, before, after } = require('node:test')
const assert = require('node:assert/strict')
const { createAnalysisPreview, PREVIEW_PROJECT_ID, PREVIEW_WINDOWS } = require('./analysis-preview-data.ts')

const originalFetch = globalThis.fetch
before(() => { globalThis.fetch = () => { throw new Error('Public preview must never make a network request') } })
after(() => { globalThis.fetch = originalFetch })

test('the initial example reconciles totals, contribution and displayed SQL', async () => {
  const { client, initialData } = createAnalysisPreview()
  const state = await client.getAnalytics(PREVIEW_PROJECT_ID)
  const result = state.runs.find(run => run.id === state.dashboards[0].latest_successful).result
  assert.equal(result.periods.current.gross - result.periods.current.refunds, result.periods.current.net)
  assert.equal(result.periods.current.net - result.periods.baseline.net, result.changes.net)
  assert.equal(result.contributions.reduce((sum, item) => sum + item.change, 0), result.changes.net)
  assert.equal(result.evidence[0].data[0].net_revenue, 105600)
  assert.match(result.evidence[0].sql, /2026-09-15/)
  assert.match(result.limitations[0], /预置案例/)
  initialData.analytics.dashboards[0].definition.name = 'modified by consumer'
  assert.equal((await client.getAnalytics(PREVIEW_PROJECT_ID)).dashboards[0].definition.name, '收入变化复盘')
})

test('investigation preserves the source snapshot and distinguishes contribution from causality', async () => {
  const { client } = createAnalysisPreview()
  const before = await client.getAnalyticsRun(PREVIEW_PROJECT_ID, 'demo-refresh')
  const investigation = await client.startAnalyticsInvestigation(PREVIEW_PROJECT_ID, 'demo-revenue', before.id)
  assert.equal(investigation.result.parent_refresh_id, before.id)
  assert.deepEqual(investigation.result.hypotheses.map(item => item.status), ['supported', 'inconclusive'])
  assert.deepEqual(await client.getAnalyticsRun(PREVIEW_PROJECT_ID, before.id), before)
  const saved = await client.saveAnalysisPlaybook(PREVIEW_PROJECT_ID, investigation.id, '保存的复盘')
  assert.equal(saved.parent_id, investigation.id)
})

test('a new-period rerun creates an independent result and keeps the old evidence', async () => {
  const preview = createAnalysisPreview(), { client } = preview
  const old = await client.getAnalyticsRun(PREVIEW_PROJECT_ID, 'demo-refresh')
  const run = await client.rerunAnalysisPlaybook(PREVIEW_PROJECT_ID, 'demo-playbook', PREVIEW_WINDOWS[1])
  assert.equal(run.operation, 'rerun')
  assert.equal(run.result.periods.current.net, 140400)
  assert.equal(run.result.changes.net_rate, 0.08)
  assert.equal(run.result.contributions.reduce((sum, item) => sum + item.change, 0), 10400)
  assert.match(run.result.evidence[0].sql, /2026-10-15/)
  assert.notEqual(run.result.evidence_id, old.result.evidence_id)
  assert.deepEqual(await client.getAnalyticsRun(PREVIEW_PROJECT_ID, old.id), old)
  assert.equal((await client.getAnalytics(PREVIEW_PROJECT_ID)).dashboards[0].latest_successful, run.id)
  assert.equal(preview.initialData.analytics.dashboards[0].latest_successful, run.id)
})

test('unsupported dates fail without publishing a fabricated result', async () => {
  const { client } = createAnalysisPreview()
  const before = await client.getAnalytics(PREVIEW_PROJECT_ID)
  await assert.rejects(client.startAnalyticsRefresh(PREVIEW_PROJECT_ID, 'demo-revenue', { ...PREVIEW_WINDOWS[0], current_end: '2026-09-30' }), /公开演示仅提供/)
  assert.deepEqual(await client.getAnalytics(PREVIEW_PROJECT_ID), before)
})

test('every operation rejects other projects without falling back to live APIs', async () => {
  const { client, initialData } = createAnalysisPreview()
  const calls = [
    () => client.getAnalytics('real-project'),
    () => client.getDataProjectSchema('real-project'),
    () => client.getAnalyticsRun('real-project', 'demo-refresh'),
    () => client.saveAnalyticsDashboard('real-project', initialData.analytics.dashboards[0].definition),
    () => client.confirmAnalyticsDashboard('real-project', initialData.analytics.dashboards[0]),
    () => client.startAnalyticsRefresh('real-project', 'demo-revenue', PREVIEW_WINDOWS[0]),
    () => client.startAnalyticsInvestigation('real-project', 'demo-revenue', 'demo-refresh'),
    () => client.cancelAnalyticsRun('real-project', 'demo-refresh'),
    () => client.saveAnalysisPlaybook('real-project', 'demo-investigation', 'test'),
    () => client.rerunAnalysisPlaybook('real-project', 'demo-playbook', PREVIEW_WINDOWS[0]),
  ]
  for (const call of calls) await assert.rejects(call(), /只能访问当前合成项目/)
})

test('unsupported writes and invalid references preserve the example', async () => {
  const { client, initialData } = createAnalysisPreview()
  await assert.rejects(client.saveAnalyticsDashboard(PREVIEW_PROJECT_ID, initialData.analytics.dashboards[0].definition), /固定收入口径/)
  await assert.rejects(client.getAnalyticsRun(PREVIEW_PROJECT_ID, 'unknown'), /运行不存在/)
  await assert.rejects(client.startAnalyticsInvestigation(PREVIEW_PROJECT_ID, 'unknown', 'demo-refresh'), /看板不存在/)
  await assert.rejects(client.rerunAnalysisPlaybook(PREVIEW_PROJECT_ID, 'unknown', PREVIEW_WINDOWS[0]), /方法不存在/)
  await assert.rejects(client.saveAnalysisPlaybook(PREVIEW_PROJECT_ID, 'demo-refresh', 'method'), /先完成调查/)
  assert.deepEqual(await client.getAnalytics(PREVIEW_PROJECT_ID), initialData.analytics)
})

test('preview instances and returned results cannot mutate each other', async () => {
  const first = createAnalysisPreview(), second = createAnalysisPreview()
  const run = await first.client.rerunAnalysisPlaybook(PREVIEW_PROJECT_ID, 'demo-playbook', PREVIEW_WINDOWS[1])
  run.result.definition.name = 'changed'
  assert.equal((await first.client.getAnalyticsRun(PREVIEW_PROJECT_ID, run.id)).result.definition.name, '收入变化复盘')
  assert.equal((await second.client.getAnalytics(PREVIEW_PROJECT_ID)).runs.length, 3)
  const schema = await first.client.getDataProjectSchema(PREVIEW_PROJECT_ID)
  schema.tables[0].columns.length = 0
  assert.ok((await second.client.getDataProjectSchema(PREVIEW_PROJECT_ID)).tables[0].columns.length > 0)
})
