import { request } from '@/lib/api'

export interface QueryParameter { name: string; label: string; kind: 'date' | 'number' | 'enum'; choices?: string[] }
export interface QueryDraft {
  name: string; objective: string; sql: string; parameters: QueryParameter[]; summary: string
  assumptions: string[]; author: 'analyst' | 'ai'
}
export interface QueryDefinition extends QueryDraft { semantic_status: 'confirmed' | 'unconfirmed' }
export interface Asset<T> { id: string; project_id: string; revision: number; definition: T; created_at: string }
export interface ChartSpec { kind: 'table' | 'bar' | 'line'; x: string | null; y: string | null; color: string; decimals: number }
export interface ChartDefinition { name: string; result_id: string; spec: ChartSpec; query_id?: string; query_revision?: number }
export interface DashboardCard { id: string; chart_id: string; chart_revision: number; parameter_mapping: Record<string, string>; span: 1 | 2 }
export interface DashboardDraft { name: string; description: string; columns: 1 | 2; parameters: QueryParameter[]; cards: DashboardCard[] }
export interface BatchCard { id: string; name: string; status: string; span: 1 | 2; result_id: string; query_revision: number; queried_at: string; kind: ChartSpec['kind']; row_count: number; error?: string }
export interface DashboardBatch { batch_id: string; dashboard_id: string; dashboard_revision: number; name: string; columns: 1 | 2; parameters: Record<string, unknown>; cards: BatchCard[]; completed_at: string }
export interface ResultSnapshot {
  id: string; query_id: string; query_revision: number; parameters: Record<string, unknown>
  columns: string[]; types: Record<string, string>; row_count: number; completeness: 'complete' | 'capped' | 'unknown'
  sql: string; queried_at: string; semantic_status: string; checks: { kind: string; message?: string }[]
  rows?: Record<string, unknown>[]; offset?: number
}
export interface WorkspaceOperation {
  id: string; kind: 'query' | 'proposal' | 'chart' | 'dashboard'; target_id: string | null; revision: number | null
  status: string; session_id: string | null; runtime_id: string | null; error: string | null; created_at: string
  output: null | ({ result_id?: string; snapshot?: ResultSnapshot; proposal_id?: string; definition?: QueryDefinition; clarification?: string; chart_id?: string; chart_revision?: number } & Partial<DashboardBatch>)
}
export interface WorkspaceOverview { queries: Asset<QueryDefinition>[]; charts: Asset<ChartDefinition>[]; dashboards: Asset<DashboardDraft>[]; operations: WorkspaceOperation[] }
export interface Recommendation { spec: ChartSpec; reason: string }
export const isActive = (operation: WorkspaceOperation) => ['queued', 'running', 'finalizing'].includes(operation.status)

export function workspaceApi(projectId: string) {
  const base = `/api/data-projects/${encodeURIComponent(projectId)}/workspace`
  const post = <T>(path: string, body: unknown) => request<T>(base + path, { method: 'POST', body: JSON.stringify(body) })
  return {
    overview: () => request<WorkspaceOverview>(base),
    query: (id: string, revision?: number) => request<Asset<QueryDefinition>>(`${base}/queries/${id}${revision ? `?revision=${revision}` : ''}`),
    saveQuery: (definition: QueryDraft, current?: Asset<QueryDefinition> | null, confirm_semantics = false) =>
      request<Asset<QueryDefinition>>(base + '/queries' + (current ? `/${current.id}` : ''), {
        method: current ? 'PUT' : 'POST', body: JSON.stringify({ definition, expected_revision: current?.revision, confirm_semantics }),
      }),
    propose: (objective: string, current?: Asset<QueryDefinition> | null) => post<WorkspaceOperation>('/query-proposals', {
      objective, query_id: current?.id, base_revision: current?.revision, request_key: crypto.randomUUID(),
    }),
    apply: (id: string, expected_revision: number | null) => post<Asset<QueryDefinition>>(`/query-proposals/${id}/apply`, { expected_revision }),
    execute: (query: Asset<QueryDefinition>, parameters: Record<string, unknown>, request_key: string) =>
      post<WorkspaceOperation>(`/queries/${query.id}/executions`, { revision: query.revision, parameters, request_key }),
    operation: (id: string) => request<WorkspaceOperation>(`${base}/executions/${id}`),
    cancel: (id: string) => post<{ accepted: boolean }>(`/executions/${id}/cancel`, {}),
    result: (id: string, offset = 0) => request<ResultSnapshot>(`${base}/results/${id}/rows?offset=${offset}&limit=50`),
    recommend: (id: string) => request<Recommendation[]>(`${base}/chart-recommendations?result_id=${encodeURIComponent(id)}`),
    saveChart: (definition: ChartDefinition, current?: Asset<ChartDefinition> | null) =>
      request<Asset<ChartDefinition>>(base + '/charts' + (current ? `/${current.id}` : ''), {
        method: current ? 'PUT' : 'POST', body: JSON.stringify({ definition, expected_revision: current?.revision }),
      }),
    render: (chart: Asset<ChartDefinition>) => post<WorkspaceOperation>(`/charts/${chart.id}/render`, { revision: chart.revision, request_key: crypto.randomUUID() }),
    chartHtml: (id: string) => request<string>(`${base}/executions/${id}/chart`, { responseType: 'text' }),
    chart: (id: string, revision: number) => request<Asset<ChartDefinition>>(`${base}/charts/${id}?revision=${revision}`),
    saveDashboard: (definition: DashboardDraft, current?: Asset<DashboardDraft> | null) =>
      request<Asset<DashboardDraft>>(base + '/dashboards' + (current ? `/${current.id}` : ''), {
        method: current ? 'PUT' : 'POST', body: JSON.stringify({ definition, expected_revision: current?.revision }),
      }),
    refreshDashboard: (dashboard: Asset<DashboardDraft>, parameters: Record<string, unknown>) => post<WorkspaceOperation>(`/dashboards/${dashboard.id}/refresh`, { revision: dashboard.revision, parameters, request_key: crypto.randomUUID() }),
    dashboardBatch: (id: string) => request<WorkspaceOperation | null>(`${base}/dashboards/${id}/batch`),
    dashboardCardHtml: (operation: string, card: string) => request<string>(`${base}/executions/${operation}/cards/${card}`, { responseType: 'text' }),
    dashboardLayout: (charts: { chart_id: string; chart_revision: number }[]) => post<{ columns: 1 | 2; cards: { span: 1 | 2 }[]; reason: string }>('/dashboard-layout', { charts }),
  }
}
