'use client'

import Link from 'next/link'
import { useParams, useRouter } from 'next/navigation'
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
} from 'react'
import {
  ArrowLeft,
  ArrowRight,
  Database,
  FileArchive,
  FileSpreadsheet,
  GitGraph,
  Hammer,
  Loader2,
  RefreshCw,
  UploadCloud,
} from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import KnowledgeGraph from '@/components/KnowledgeGraph'
import {
  getDataSpace,
  getDataSpaceTaskStatus,
  ingestDataSpace,
  rebuildDataSpaceKB,
  uploadDataSpaceFilesChunked,
  LARGE_FILE_THRESHOLD,
} from '@/lib/api'
import type {
  DataSpaceDetailResponse,
  DataSpaceIngestResponse,
  DataSpaceTaskInfo,
  DataSpaceTaskStatus,
} from '@/types'

// F6: 自动推断表名（与后端 _csv_to_table_name 保持一致，仅用于预览）
const TEMP_PREFIXES = ['tmp_', 'temp_', 'test_', 'bak_', 'backup_']
const TABLE_NAME_RE = /^[a-zA-Z_][a-zA-Z0-9_]*$/

function inferTableName(filename: string): string {
  const stem = filename.replace(/\.csv$/i, '').replace(/\W+/g, '_').replace(/^_+|_+$/g, '')
  let cleaned = stem
  for (const prefix of TEMP_PREFIXES) {
    if (cleaned.toLowerCase().startsWith(prefix) && cleaned.length > prefix.length) {
      cleaned = cleaned.slice(prefix.length)
      break
    }
  }
  if (cleaned && /^\d/.test(cleaned)) cleaned = `t_${cleaned}`
  return cleaned || 'unnamed_table'
}

function isValidTableName(name: string): boolean {
  return TABLE_NAME_RE.test(name)
}

const TERMINAL_STATUSES: DataSpaceTaskStatus[] = [
  'done',
  'ingest_failed',
  'build_kb_failed',
  'cleanup_failed',
]

function isTerminal(status: string): boolean {
  return TERMINAL_STATUSES.includes(status as DataSpaceTaskStatus)
}

function statusLabel(status: string): string {
  switch (status) {
    case 'pending':         return '排队中'
    case 'ingesting':       return '导入 CSV…'
    case 'building_kb':     return '构建知识库…'
    case 'done':            return '已完成'
    case 'ingest_failed':   return '导入失败'
    case 'build_kb_failed': return '知识库构建失败'
    case 'cleanup_failed':  return '清理临时目录失败'
    default:                return status
  }
}

function progressPercent(status: string): number {
  switch (status) {
    case 'pending':     return 5
    case 'ingesting':   return 35
    case 'building_kb': return 75
    case 'done':        return 100
    default:            return 100
  }
}

export default function DataSpaceDetailPage() {
  const params = useParams<{ id: string }>()
  const router = useRouter()
  const spaceId = decodeURIComponent(params?.id ?? '')

  const [detail, setDetail] = useState<DataSpaceDetailResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [files, setFiles] = useState<File[]>([])
  const [archive, setArchive] = useState<File | null>(null)
  const [uploadMode, setUploadMode] = useState<'files' | 'archive'>('files')
  const [submitting, setSubmitting] = useState(false)
  // F6: 每个文件的自定义表名（key = 文件名，value = 用户指定的表名）
  const [tableNameOverrides, setTableNameOverrides] = useState<Record<string, string>>({})
  // F7: 已展开 PK 候选列表的表名集合
  const [expandedPKTables, setExpandedPKTables] = useState<Set<string>>(new Set())

  const [task, setTask] = useState<DataSpaceTaskInfo | null>(null)
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)
  const pollTimer = useRef<ReturnType<typeof setInterval> | null>(null)

  const fetchDetail = useCallback(async () => {
    setError(null)
    try {
      const r = await getDataSpace(spaceId)
      setDetail(r)
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载失败')
    } finally {
      setLoading(false)
    }
  }, [spaceId])

  useEffect(() => {
    if (!spaceId) return
    void fetchDetail()
  }, [spaceId, fetchDetail])

  // 轮询任务状态
  const stopPolling = useCallback(() => {
    if (pollTimer.current) {
      clearInterval(pollTimer.current)
      pollTimer.current = null
    }
  }, [])

  const startPolling = useCallback(
    (taskId: string) => {
      stopPolling()
      pollTimer.current = setInterval(async () => {
        try {
          const r = await getDataSpaceTaskStatus(spaceId, taskId)
          setTask(r)
          if (isTerminal(r.status)) {
            stopPolling()
            await fetchDetail()  // 拉一次最新摘要
          }
        } catch (err) {
          setError(err instanceof Error ? err.message : '轮询任务失败')
          stopPolling()
        }
      }, 1500)
    },
    [spaceId, fetchDetail, stopPolling],
  )

  useEffect(() => () => stopPolling(), [stopPolling])

  const handleFilesChange = (newFiles: File[]) => {
    setFiles(newFiles)
    // F6: 为每个新文件初始化推断的表名
    const overrides: Record<string, string> = {}
    for (const f of newFiles) {
      overrides[f.name] = inferTableName(f.name)
    }
    setTableNameOverrides(overrides)
  }

  const handleSubmitIngest = async () => {
    if (uploadMode === 'files' && files.length === 0) return
    if (uploadMode === 'archive' && !archive) return
    setSubmitting(true)
    setError(null)
    setTask(null)
    setUploadProgress(null)
    try {
      // F6: 只传有实际变化的 overrides（与推断名不同的才算用户手动指定）
      const effectiveOverrides: Record<string, string> = {}
      for (const f of files) {
        const override = tableNameOverrides[f.name]
        const defaultName = inferTableName(f.name)
        if (override && override !== defaultName && isValidTableName(override)) {
          effectiveOverrides[f.name.replace(/\.csv$/i, '')] = override
        }
      }

      let r: DataSpaceIngestResponse
      const needsChunked = uploadMode === 'files' && files.some(f => f.size > LARGE_FILE_THRESHOLD)

      if (needsChunked) {
        setUploadProgress(0)
        r = await uploadDataSpaceFilesChunked(
          spaceId,
          files,
          pct => setUploadProgress(pct),
          Object.keys(effectiveOverrides).length > 0 ? effectiveOverrides : undefined,
        )
        setUploadProgress(null)
      } else {
        // 单整包上传也显示进度（archive 模式 + 小批 CSV 都走这里）
        setUploadProgress(0)
        r = await ingestDataSpace(
          spaceId,
          {
            files: uploadMode === 'files' ? files : undefined,
            archive: uploadMode === 'archive' && archive ? archive : undefined,
            tableNameOverrides: Object.keys(effectiveOverrides).length > 0 ? effectiveOverrides : undefined,
          },
          pct => setUploadProgress(pct),
        )
        setUploadProgress(null)
      }

      setTask({
        task_id: r.task_id,
        space_id: spaceId,
        status: r.status,
        started_at: new Date().toISOString(),
      })
      startPolling(r.task_id)
      setFiles([])
      setArchive(null)
      setTableNameOverrides({})
    } catch (err) {
      setError(err instanceof Error ? err.message : '上传失败')
    } finally {
      setSubmitting(false)
      setUploadProgress(null)
    }
  }

  const handleRebuildKB = async () => {
    setError(null)
    try {
      const r = await rebuildDataSpaceKB(spaceId)
      setTask({
        task_id: r.task_id,
        space_id: spaceId,
        status: r.status,
        started_at: new Date().toISOString(),
      })
      startPolling(r.task_id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '重建知识库失败')
    }
  }

  const summary = detail?.ingest_summary
  const showRebuildButton =
    detail?.last_task_status === 'build_kb_failed' ||
    (detail?.ingest_report_path && (!summary || summary.table_count === 0))

  return (
    <AppShell>
      <div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 40px' }}>
        <div style={{ maxWidth: '1100px', margin: '0 auto', display: 'grid', gap: '22px' }}>
          {/* 返回 + 标题 */}
          <header style={{ display: 'grid', gap: '8px' }}>
            <button
              onClick={() => router.push('/dataspaces')}
              style={ghostButtonStyle}
            >
              <ArrowLeft size={14} style={{ marginRight: 6 }} />
              返回数据空间列表
            </button>
            <div style={{ color: 'var(--text-muted)', fontSize: '13px', letterSpacing: '0.12em' }}>
              DATA SPACE
            </div>
            <h1 style={{ margin: 0, color: 'var(--text-bright)', fontSize: '32px', letterSpacing: '-0.04em' }}>
              {loading ? '加载中…' : detail?.name ?? spaceId}
            </h1>
            {detail?.description && (
              <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px' }}>
                {detail.description}
              </p>
            )}
            <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
              ID: <code>{spaceId}</code>
              {/* F4: 只显示文件名，不暴露服务器物理路径 */}
              <> · DuckDB: <code>{`${spaceId}.duckdb`}</code></>
            </div>
          </header>

          {error && (
            <div style={{ ...cardStyle, color: '#f85149' }}>错误：{error}</div>
          )}

          {/* 上传 */}
          <section style={cardStyle}>
            <div style={sectionHeaderStyle}>
              <div style={iconWrapStyle}><UploadCloud size={16} /></div>
              <div>
                <div style={sectionTitleStyle}>上传 CSV 数据</div>
                <div style={sectionDescStyle}>
                  上传完成后会自动导入 DuckDB 并构建知识库。zip 内必须扁平 .csv，禁止嵌套目录。
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', gap: '8px' }}>
              <button
                onClick={() => setUploadMode('files')}
                style={uploadMode === 'files' ? primaryButtonStyle : ghostButtonStyle}
              >
                <FileSpreadsheet size={14} style={{ marginRight: 6 }} />
                多 CSV
              </button>
              <button
                onClick={() => setUploadMode('archive')}
                style={uploadMode === 'archive' ? primaryButtonStyle : ghostButtonStyle}
              >
                <FileArchive size={14} style={{ marginRight: 6 }} />
                单个 zip
              </button>
            </div>

            {uploadMode === 'files' ? (
              <input
                type="file"
                accept=".csv"
                multiple
                onChange={e => handleFilesChange(e.target.files ? Array.from(e.target.files) : [])}
                style={fieldStyle}
                disabled={submitting}
              />
            ) : (
              <input
                type="file"
                accept=".zip"
                onChange={e => setArchive(e.target.files?.[0] ?? null)}
                style={fieldStyle}
                disabled={submitting}
              />
            )}

            {/* F6: 文件表名预览与内联编辑 */}
            {uploadMode === 'files' && files.length > 0 && (
              <div style={{ display: 'grid', gap: '6px' }}>
                <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
                  已选 {files.length} 个文件 · 总计 {humanSize(files.reduce((s, f) => s + f.size, 0))}
                </div>
                {files.map(f => {
                  const override = tableNameOverrides[f.name] ?? inferTableName(f.name)
                  const autoName = inferTableName(f.name)
                  const isUserModified = override !== autoName
                  const isInvalid = !isValidTableName(override)
                  return (
                    <div key={f.name} style={{ display: 'flex', alignItems: 'center', gap: '8px', fontSize: '12px' }}>
                      <span style={{ color: 'var(--text-muted)', flexShrink: 0 }}>{f.name}</span>
                      <span style={{ color: 'var(--text-muted)' }}>→</span>
                      <span style={{ color: 'var(--text-muted)', fontSize: '11px' }}>将创建表：</span>
                      <input
                        value={override}
                        onChange={e => setTableNameOverrides(prev => ({ ...prev, [f.name]: e.target.value }))}
                        disabled={submitting}
                        style={{
                          flex: 1, minWidth: 0, padding: '3px 8px',
                          borderRadius: '8px', fontSize: '12px', fontFamily: 'monospace',
                          border: `1px solid ${isInvalid ? '#f85149' : isUserModified ? 'var(--brand)' : 'var(--layer-border)'}`,
                          background: 'rgba(255,255,255,0.04)', color: 'var(--text)',
                        }}
                      />
                      {autoName !== f.name.replace(/\.csv$/i, '') && !isUserModified && (
                        <span style={{ color: 'var(--text-muted)', fontSize: '11px', whiteSpace: 'nowrap' }}>
                          （已去除临时前缀）
                        </span>
                      )}
                      {isInvalid && (
                        <span style={{ color: '#f85149', fontSize: '11px', whiteSpace: 'nowrap' }}>
                          格式不合法
                        </span>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
            {uploadMode === 'archive' && archive && (
              <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
                {archive.name} · {humanSize(archive.size)}
              </div>
            )}

            <div>
              <button
                onClick={handleSubmitIngest}
                disabled={
                  submitting ||
                  (uploadMode === 'files' && files.length === 0) ||
                  (uploadMode === 'archive' && !archive)
                }
                style={primaryButtonStyle}
              >
                {submitting && uploadProgress === null ? '提交中…' : submitting ? '上传中…' : '上传并构建'}
              </button>
            </div>

            {uploadProgress !== null && (
              <div style={{ display: 'grid', gap: '6px' }}>
                <div style={{ color: 'var(--text-muted)', fontSize: '12px' }}>
                  文件上传中… {uploadProgress}%
                </div>
                <div style={{
                  width: '100%', height: '6px', borderRadius: '999px',
                  background: 'rgba(255,255,255,0.05)', overflow: 'hidden',
                }}>
                  <div style={{
                    width: `${uploadProgress}%`,
                    height: '100%',
                    background: 'var(--brand)',
                    transition: 'width 0.2s ease',
                  }} />
                </div>
              </div>
            )}
          </section>

          {/* 进度 */}
          {task && (
            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}>
                  {isTerminal(task.status) ? <Database size={16} /> : <Loader2 size={16} className="spin" />}
                </div>
                <div style={{ flex: 1 }}>
                  <div style={sectionTitleStyle}>{statusLabel(task.status)}</div>
                  <div style={sectionDescStyle}>
                    任务 ID: <code>{task.task_id}</code>
                  </div>
                </div>
              </div>

              <div style={{
                width: '100%', height: '8px', borderRadius: '999px',
                background: 'rgba(255,255,255,0.05)', overflow: 'hidden',
              }}>
                <div style={{
                  width: `${progressPercent(task.status)}%`,
                  height: '100%',
                  background: task.status.endsWith('_failed') ? '#f85149' : 'var(--brand)',
                  transition: 'width 0.4s ease',
                }} />
              </div>

              {task.error && (
                <div style={{ color: '#f85149', fontSize: '13px' }}>失败原因：{task.error}</div>
              )}
              {task.status === 'done' && task.kb_summary && (
                <div style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
                  KB 三层构建完成；详情见下方表格摘要。
                </div>
              )}
            </section>
          )}

          {/* IngestReport 摘要 */}
          {summary && (
            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}><Database size={16} /></div>
                <div style={{ flex: 1 }}>
                  <div style={sectionTitleStyle}>导入报告</div>
                  <div style={sectionDescStyle}>
                    共 {summary.table_count} 张表 · 总计 {summary.total_row_count.toLocaleString()} 行 ·
                    FK 候选 {summary.fk_candidate_count} 条 ·
                    跳过文件 {summary.skipped_file_count} 个
                  </div>
                </div>
                <button onClick={fetchDetail} style={ghostButtonStyle}>
                  <RefreshCw size={14} style={{ marginRight: 6 }} />
                  刷新
                </button>
              </div>

              <div style={{ overflowX: 'auto' }}>
                <table style={tableStyle}>
                  <thead>
                    <tr>
                      <th style={thStyle}>表名</th>
                      <th style={thStyle}>行数</th>
                      <th style={thStyle}>列数</th>
                      <th style={thStyle}>主键候选</th>
                      <th style={thStyle}>复合主键候选</th>
                    </tr>
                  </thead>
                  <tbody>
                    {summary.tables.map(t => (
                      <tr key={t.table}>
                        <td style={tdStyle}><code>{t.table}</code></td>
                        <td style={tdStyle}>{t.row_count.toLocaleString()}</td>
                        <td style={tdStyle}>{t.column_count}</td>
                        <td style={tdStyle}>
                          {t.pk_candidates.length === 0
                            ? <span style={{ color: 'var(--text-muted)' }}>-</span>
                            : (() => {
                                const isExpanded = expandedPKTables.has(t.table)
                                const visible = isExpanded ? t.pk_candidates : t.pk_candidates.slice(0, 3)
                                const hidden = t.pk_candidates.length - 3
                                return (
                                  <>
                                    {visible.map(c => <code key={c} style={codePillStyle}>{c}</code>)}
                                    {!isExpanded && hidden > 0 && (
                                      <button
                                        onClick={() => setExpandedPKTables(prev => new Set([...prev, t.table]))}
                                        style={{ background: 'none', border: 'none', cursor: 'pointer',
                                                 color: 'var(--text-muted)', fontSize: '11px', padding: '2px 4px' }}
                                      >
                                        另有 {hidden} 个候选，置信度较低
                                      </button>
                                    )}
                                    {isExpanded && hidden > 0 && (
                                      <button
                                        onClick={() => setExpandedPKTables(prev => {
                                          const next = new Set(prev); next.delete(t.table); return next
                                        })}
                                        style={{ background: 'none', border: 'none', cursor: 'pointer',
                                                 color: 'var(--text-muted)', fontSize: '11px', padding: '2px 4px' }}
                                      >
                                        收起
                                      </button>
                                    )}
                                  </>
                                )
                              })()
                          }
                        </td>
                        <td style={tdStyle}>
                          {t.composite_pk_candidates.length > 0
                            ? t.composite_pk_candidates.map((combo, i) => (
                                <code key={i} style={codePillStyle}>{combo.join(' + ')}</code>
                              ))
                            : <span style={{ color: 'var(--text-muted)' }}>-</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {summary.fk_candidates.length > 0 && (
                <div>
                  <div style={{ ...sectionTitleStyle, fontSize: '14px', marginTop: '8px' }}>
                    外键候选（前 {Math.min(summary.fk_candidates.length, 50)} 条）
                  </div>
                  <ul style={{ margin: '8px 0 0', padding: 0, listStyle: 'none', fontSize: '12px', color: 'var(--text-muted)' }}>
                    {summary.fk_candidates.slice(0, 50).map((fk, i) => (
                      <li key={i} style={{ padding: '4px 0' }}>
                        <code>{fk.from_table}.{fk.from_col}</code> →
                        <code style={{ marginLeft: 6 }}>{fk.to_table}.{fk.to_col}</code>
                        {typeof fk.overlap_pct === 'number' && (
                          <span style={{ marginLeft: 8 }}>overlap = {(fk.overlap_pct * 100).toFixed(1)}%</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
          )}

          {/* 重建 KB（KB 失败时露出） */}
          {showRebuildButton && (
            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}><Hammer size={16} /></div>
                <div style={{ flex: 1 }}>
                  <div style={sectionTitleStyle}>重建知识库</div>
                  <div style={sectionDescStyle}>
                    若上次知识库构建失败或为空，可在不重新上传的前提下重建（会清掉旧 KB 重写）。
                  </div>
                </div>
              </div>
              <div>
                <button onClick={handleRebuildKB} style={primaryButtonStyle}>
                  <Hammer size={14} style={{ marginRight: 6 }} />
                  立即重建
                </button>
              </div>
            </section>
          )}

          {/* 知识图谱可视化 */}
          {detail?.last_task_status === 'done' && (
            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}><GitGraph size={16} /></div>
                <div style={{ flex: 1 }}>
                  <div style={sectionTitleStyle}>表关系图谱</div>
                  <div style={sectionDescStyle}>
                    交互式 ER 图——拖拽移动、滚轮缩放、悬停查看关联细节。
                    颜色按业务域分类，连线颜色表示基数类型（绿=1:1 · 蓝=1:N · 红=N:N 虚线）。
                  </div>
                </div>
              </div>
              <KnowledgeGraph spaceId={spaceId} height={480} />
            </section>
          )}

          {/* Data Project 引导：DataSpace 是可复用数据源，不再挂载到单一会话。 */}
          <section style={{
            ...cardStyle,
            background: detail?.last_task_status === 'done'
              ? 'color-mix(in srgb, var(--brand) 8%, var(--surface) 92%)'
              : 'color-mix(in srgb, var(--surface) 88%, transparent)',
            borderColor: detail?.last_task_status === 'done' ? 'color-mix(in srgb, var(--brand) 30%, var(--layer-border))' : 'var(--layer-border)',
          }}>
            <div style={sectionHeaderStyle}>
              <div style={{ ...iconWrapStyle, background: detail?.last_task_status === 'done' ? 'color-mix(in srgb, var(--brand) 18%, transparent)' : 'rgba(255,255,255,0.05)' }}>
                <ArrowRight size={16} />
              </div>
              <div style={{ flex: 1 }}>
                <div style={sectionTitleStyle}>
                  {detail?.last_task_status === 'done' ? '数据空间已就绪，绑定到数据项目' : '完成后绑定本数据空间到数据项目'}
                </div>
                <div style={sectionDescStyle}>
                  {detail?.last_task_status === 'done'
                    ? '可新建数据项目并引用此数据空间；之后从项目中创建会话并开始调查。'
                    : '请先上传数据并等待知识库构建完成。'}
                </div>
              </div>
              {detail?.last_task_status === 'done' ? (
                <Link
                  href={`/database?dataspace=${encodeURIComponent(spaceId)}`}
                  style={{
                    border: 'none', borderRadius: '14px', background: 'var(--brand)', color: '#fff',
                    padding: '10px 18px', fontWeight: 700, fontSize: '14px',
                    textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: '6px',
                    whiteSpace: 'nowrap',
                  }}
                >
                  绑定到数据项目 →
                </Link>
              ) : (
                <span style={{ color: 'var(--text-muted)', fontSize: '13px', whiteSpace: 'nowrap' }}>
                  请先构建知识库
                </span>
              )}
            </div>
          </section>
        </div>
      </div>

      <style jsx>{`
        .spin { animation: spin 1s linear infinite; }
        @keyframes spin { from { transform: rotate(0deg); } to { transform: rotate(360deg); } }
      `}</style>
    </AppShell>
  )
}

function humanSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
}

const cardStyle: CSSProperties = {
  borderRadius: '24px',
  border: '1px solid var(--layer-border)',
  background: 'color-mix(in srgb, var(--surface) 88%, transparent)',
  padding: '20px',
  display: 'grid',
  gap: '16px',
}

const sectionHeaderStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
}

const iconWrapStyle: CSSProperties = {
  width: '38px',
  height: '38px',
  borderRadius: '14px',
  display: 'grid',
  placeItems: 'center',
  background: 'rgba(255,255,255,0.05)',
  color: 'var(--brand)',
}

const sectionTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontWeight: 700,
  fontSize: '16px',
}

const sectionDescStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
  marginTop: '2px',
}

const fieldStyle: CSSProperties = {
  width: '100%',
  borderRadius: '14px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text)',
  padding: '12px 14px',
}

const primaryButtonStyle: CSSProperties = {
  border: 'none',
  borderRadius: '14px',
  background: 'var(--brand)',
  color: 'white',
  padding: '10px 16px',
  fontWeight: 700,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
}

const ghostButtonStyle: CSSProperties = {
  border: '1px solid var(--layer-border)',
  background: 'transparent',
  color: 'var(--text)',
  padding: '8px 12px',
  borderRadius: '12px',
  cursor: 'pointer',
  fontSize: '13px',
  display: 'inline-flex',
  alignItems: 'center',
}

const tableStyle: CSSProperties = {
  width: '100%',
  borderCollapse: 'collapse',
  fontSize: '13px',
}

const thStyle: CSSProperties = {
  textAlign: 'left',
  padding: '10px 12px',
  borderBottom: '1px solid var(--layer-border)',
  color: 'var(--text-muted)',
  fontSize: '12px',
  letterSpacing: '0.05em',
  fontWeight: 600,
}

const tdStyle: CSSProperties = {
  padding: '12px',
  borderBottom: '1px solid color-mix(in srgb, var(--layer-border) 50%, transparent)',
  color: 'var(--text)',
  verticalAlign: 'top',
}

const codePillStyle: CSSProperties = {
  display: 'inline-block',
  padding: '2px 8px',
  borderRadius: '8px',
  background: 'rgba(255,255,255,0.06)',
  color: 'var(--text-bright)',
  fontSize: '12px',
  marginRight: '4px',
  marginBottom: '4px',
}
