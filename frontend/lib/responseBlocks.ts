import type {
  AssistantChartRefBlock,
  AssistantParagraphBlock,
  AssistantResponseBlock,
  AssistantTableRefBlock,
  ChartItem,
  TableItem,
} from '@/types'

type UnknownRecord = Record<string, unknown>

function isRecord(value: unknown): value is UnknownRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value : undefined
}

function asIndex(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : undefined
}

function pickBlockArray(source: UnknownRecord): unknown {
  return source.blocks ?? source.responseBlocks ?? source.response_blocks
}

function normalizeBlock(raw: unknown): AssistantResponseBlock | null {
  if (!isRecord(raw) || typeof raw.type !== 'string') return null

  switch (raw.type) {
    case 'workspace_ref':
      return raw.version === 1 && typeof raw.project_id === 'string' && typeof raw.session_id === 'string' && typeof raw.id === 'string' && ['query', 'chart', 'dashboard'].includes(String(raw.kind))
        ? raw as unknown as AssistantResponseBlock : null
    case 'paragraph':
      return { ...raw, type: 'paragraph' } as AssistantParagraphBlock
    case 'chart_ref':
      return { ...raw, type: 'chart_ref' } as AssistantChartRefBlock
    case 'table_ref':
      return { ...raw, type: 'table_ref' } as AssistantTableRefBlock
    default:
      return null
  }
}

function normalizeBlockArray(raw: unknown): AssistantResponseBlock[] {
  if (!Array.isArray(raw)) return []
  return raw
    .map(normalizeBlock)
    .filter((block): block is AssistantResponseBlock => block !== null)
}

function getFilenameFromUrl(url?: string): string | undefined {
  if (!url) return undefined
  const parts = url.split('/').filter(Boolean)
  const tail = parts[parts.length - 1]
  return tail ? decodeURIComponent(tail) : undefined
}

function inferChartType(filename?: string, url?: string): ChartItem['type'] {
  const target = (filename ?? url ?? '').toLowerCase()
  if (target.endsWith('.png')) return 'png'
  if (target.endsWith('.html')) return 'html'
  return undefined
}

function toChartItem(raw: unknown): ChartItem | null {
  if (!isRecord(raw)) return null

  const filename = asString(raw.filename) ?? getFilenameFromUrl(asString(raw.url))
  const url = asString(raw.url) ?? (filename ? `/api/charts/${filename}` : undefined)
  if (!filename || !url) return null

  return {
    filename,
    url,
    type: inferChartType(filename, url),
    chart_type: asString(raw.chart_type),
    ref: asString(raw.ref),
    download_url: asString(raw.download_url),
    download_filename: asString(raw.download_filename),
  }
}

function toTableItem(raw: unknown): TableItem | null {
  if (!isRecord(raw)) return null

  const filename = asString(raw.filename) ?? getFilenameFromUrl(asString(raw.url))
  const url = asString(raw.url) ?? (filename ? `/api/charts/${filename}` : undefined)
  if (!filename || !url) return null

  return {
    filename,
    url,
    table_type: asString(raw.table_type),
    ref: asString(raw.ref),
    download_url: asString(raw.download_url),
    download_filename: asString(raw.download_filename),
  }
}

function matchChartItem(
  block: AssistantChartRefBlock,
  charts: ChartItem[],
): ChartItem | null {
  const directChart = toChartItem(block.chart)
  if (directChart) return directChart

  const index = asIndex(block.ref) ?? asIndex(block.index)
  if (typeof index === 'number' && charts[index]) return charts[index]

  const chartKeyCandidates = [
    asString(block.ref),
    asString(block.filename),
    asString(block.url),
    getFilenameFromUrl(asString(block.url)),
  ].filter((candidate): candidate is string => Boolean(candidate))

  if (chartKeyCandidates.length > 0) {
    const matchedChart = [...charts]
      .sort((left, right) => {
        const leftScore = left.type === 'html' ? 1 : 0
        const rightScore = right.type === 'html' ? 1 : 0
        return rightScore - leftScore
      })
      .find(chart =>
        chartKeyCandidates.includes(chart.filename)
          || chartKeyCandidates.includes(chart.url)
          || chartKeyCandidates.includes(chart.ref ?? '')
          || chartKeyCandidates.includes(chart.chart_type ?? '')
      )
    if (matchedChart) return matchedChart
  }

  return toChartItem(block)
}

function matchTableItem(
  block: AssistantTableRefBlock,
  tables: TableItem[],
): TableItem | null {
  const directTable = toTableItem(block.table)
  if (directTable) return directTable

  const index = asIndex(block.ref) ?? asIndex(block.index)
  if (typeof index === 'number' && tables[index]) return tables[index]

  const tableKeyCandidates = [
    asString(block.ref),
    asString(block.filename),
    asString(block.url),
    getFilenameFromUrl(asString(block.url)),
  ].filter((candidate): candidate is string => Boolean(candidate))

  if (tableKeyCandidates.length > 0) {
    // 精确匹配
    const matchedTable = tables.find(table =>
      tableKeyCandidates.includes(table.filename)
        || tableKeyCandidates.includes(table.url)
        || tableKeyCandidates.includes(table.ref ?? '')
        || tableKeyCandidates.includes(table.table_type ?? '')
    )
    if (matchedTable) return matchedTable

    // 模糊匹配：block.ref 是否是 table_type/ref 的子串或前缀（兼容 LLM 生成的近似 ref）
    const fuzzyMatch = tables.find(table => {
      const t = (table.ref ?? table.table_type ?? '').toLowerCase()
      return tableKeyCandidates.some(c => {
        const lc = c.toLowerCase()
        return t.includes(lc) || lc.includes(t)
      })
    })
    if (fuzzyMatch) return fuzzyMatch
  }

  const inlineTable = toTableItem(block)
  if (inlineTable) return inlineTable

  // 兜底：如果只有一张表，直接返回（避免 ref 不精确时白屏）
  if (tables.length === 1) return tables[0]

  return null
}

export function extractResponseBlocks(source: unknown): AssistantResponseBlock[] {
  if (Array.isArray(source)) return normalizeBlockArray(source)
  if (!isRecord(source)) return []

  const directBlocks = normalizeBlockArray(pickBlockArray(source))
  if (directBlocks.length > 0) return directBlocks

  const metadata = isRecord(source.metadata) ? source.metadata : null
  return metadata ? normalizeBlockArray(pickBlockArray(metadata)) : []
}

export function hasResponseBlocks(source: unknown): boolean {
  return extractResponseBlocks(source).length > 0
}

export function getParagraphBlockText(block: AssistantParagraphBlock): string {
  return block.text ?? block.content ?? ''
}

export function resolveChartRefBlock(
  block: AssistantChartRefBlock,
  charts?: ChartItem[],
): ChartItem | null {
  return matchChartItem(block, charts ?? [])
}

export function resolveTableRefBlock(
  block: AssistantTableRefBlock,
  tables?: TableItem[],
): TableItem | null {
  return matchTableItem(block, tables ?? [])
}
