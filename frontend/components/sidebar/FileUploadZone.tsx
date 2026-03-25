'use client'

import { useCallback, useRef, useState } from 'react'
import { uploadFile, clearFile, setTableConfig } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { DataPreviewTable } from '@/components/ui/DataPreviewTable'
import type { FileInfo, StructureInfo, TableMeltConfig } from '@/types'

type UploadOp = 'idle' | 'dragging' | 'uploading' | 'error'

const ACCEPTED     = '.xlsx,.xls,.csv'
const ACCEPTED_EXT = new Set(['.xlsx', '.xls', '.csv'])

function getExt(name: string) {
  const m = name.match(/\.[^.]+$/)
  return m ? m[0].toLowerCase() : ''
}

// ── 前端 melt（宽→长）预览 ───────────────────────────────────────────────
function meltPreview(
  data:       Record<string, unknown>[],
  idVars:     string[],
  valueVars:  string[],
  varName:    string,
  valueName:  string,
): Record<string, unknown>[] {
  if (idVars.length === 0 || valueVars.length === 0) return data
  const result: Record<string, unknown>[] = []
  for (const row of data) {
    for (const vv of valueVars) {
      const newRow: Record<string, unknown> = {}
      for (const iv of idVars) newRow[iv] = row[iv]
      newRow[varName]   = vv
      newRow[valueName] = row[vv]
      result.push(newRow)
    }
  }
  return result
}

// ── 列角色类型 ──────────────────────────────────────────────────────────
type ColRole = 'dim' | 'metric' | 'exclude'

const ROLE_LABEL: Record<ColRole, string> = { dim: '维度', metric: '指标', exclude: '排除' }
const ROLE_COLOR: Record<ColRole, string> = {
  dim:     'var(--brand)',
  metric:  'var(--success)',
  exclude: 'var(--text-muted)',
}

function nextRole(r: ColRole): ColRole {
  return r === 'dim' ? 'metric' : r === 'metric' ? 'exclude' : 'dim'
}

// ── 宽表配置确认面板 ──────────────────────────────────────────────────────
function StructureConfigPanel({
  allColumns,
  rawPreview,
  structure,
  sessionId,
  onDone,
}: {
  allColumns:  string[]
  rawPreview:  Record<string, unknown>[]
  structure:   StructureInfo
  sessionId:   string
  onDone:      () => void
}) {
  const suggested = structure.suggested_config

  const initRoles = (): Record<string, ColRole> => {
    const roles: Record<string, ColRole> = {}
    const dimSet     = new Set(suggested?.id_vars    ?? structure.text_cols.slice(0, 1))
    const metricSet  = new Set(suggested?.value_vars ?? structure.year_cols)
    const excludeSet = new Set(structure.nan_cols)
    for (const col of allColumns) {
      if (excludeSet.has(col))       roles[col] = 'exclude'
      else if (dimSet.has(col))      roles[col] = 'dim'
      else if (metricSet.has(col))   roles[col] = 'metric'
      else                           roles[col] = 'metric'
    }
    return roles
  }

  const [roles,     setRoles]     = useState<Record<string, ColRole>>(initRoles)
  const [varName,   setVarName]   = useState(suggested?.var_name   ?? '年份')
  const [valueName, setValueName] = useState(suggested?.value_name ?? '值')
  const [applying,  setApplying]  = useState(false)
  const [applied,   setApplied]   = useState(false)
  // 应用后仍可展开重新调整
  const [collapsed, setCollapsed] = useState(false)

  const toggleRole = (col: string) => {
    setApplied(false)   // 角色改变后重置已应用状态
    setRoles(prev => ({ ...prev, [col]: nextRole(prev[col]) }))
  }

  const idVars    = allColumns.filter(c => roles[c] === 'dim')
  const valueVars = allColumns.filter(c => roles[c] === 'metric')

  // 实时 melt 预览
  const previewData = structure.format !== 'normal' && idVars.length > 0 && valueVars.length > 0
    ? meltPreview(rawPreview, idVars, valueVars, varName, valueName)
    : rawPreview

  const handleApply = async () => {
    if (idVars.length === 0 || valueVars.length === 0) return
    setApplying(true)
    const config: TableMeltConfig = {
      action:     'melt',
      id_vars:    idVars,
      value_vars: valueVars,
      var_name:   varName,
      value_name: valueName,
      drop_cols:  allColumns.filter(c => roles[c] === 'exclude'),
    }
    try {
      await setTableConfig(sessionId, config)
      setApplied(true)
      setCollapsed(true)
      onDone()
    } catch { /* ignore */ } finally {
      setApplying(false)
    }
  }

  const handleSkip = async () => {
    try { await setTableConfig(sessionId, null) } catch { /* ignore */ }
    onDone()
  }

  return (
    <div className="mt-2 rounded-md text-[12px]"
      style={{ border: `1px solid ${applied ? 'var(--success)' : 'var(--warning)'}`, background: 'rgba(251,191,36,0.04)', padding: '10px 12px' }}>

      {/* 标题行，点击折叠/展开 */}
      <button
        className="flex w-full items-center justify-between mb-1"
        onClick={() => setCollapsed(p => !p)}
      >
        <p className="font-semibold" style={{ color: applied ? 'var(--success)' : 'var(--warning)' }}>
          {applied ? '✓ 已配置列转换' : '⚠ 检测到宽表结构'}
        </p>
        <span style={{ color: 'var(--text-muted)', fontSize: '10px', transform: collapsed ? 'none' : 'rotate(90deg)', display: 'inline-block', transition: 'transform 0.15s' }}>▶</span>
      </button>

      {!collapsed && (
        <>
          <p className="mb-3" style={{ color: 'var(--text-muted)', lineHeight: 1.5 }}>
            点击每列切换角色，预览实时更新
          </p>

          {/* 列角色选择 */}
          <div className="flex flex-col gap-1 mb-3">
            {allColumns.map(col => {
              const role = roles[col]
              return (
                <button
                  key={col}
                  onClick={() => toggleRole(col)}
                  className="flex items-center justify-between rounded px-2 py-1 text-left transition-all"
                  style={{
                    border:     `1px solid ${role === 'exclude' ? 'var(--border)' : ROLE_COLOR[role]}`,
                    background: role === 'exclude' ? 'transparent' : `color-mix(in srgb, ${ROLE_COLOR[role]} 8%, transparent)`,
                    opacity:    role === 'exclude' ? 0.45 : 1,
                  }}
                >
                  <span className="truncate max-w-[130px]"
                    style={{ color: role === 'exclude' ? 'var(--text-muted)' : 'var(--text)' }}>
                    {structure.inferred_names[col] ?? col}
                  </span>
                  <span className="text-[10px] font-semibold shrink-0 ml-1"
                    style={{ color: ROLE_COLOR[role] }}>
                    {ROLE_LABEL[role]}
                  </span>
                </button>
              )
            })}
          </div>

          {/* 列名配置（仅宽表） */}
          {structure.format !== 'normal' && (
            <div className="flex gap-2 mb-3">
              <label className="flex flex-col gap-0.5 flex-1">
                <span style={{ color: 'var(--text-muted)' }}>时间列名</span>
                <input value={varName} onChange={e => { setVarName(e.target.value); setApplied(false) }}
                  className="rounded px-2 py-1 text-[12px] w-full"
                  style={{ border: '1px solid var(--border)', background: 'var(--surface)', color: 'var(--text)' }} />
              </label>
              <label className="flex flex-col gap-0.5 flex-1">
                <span style={{ color: 'var(--text-muted)' }}>数值列名</span>
                <input value={valueName} onChange={e => { setValueName(e.target.value); setApplied(false) }}
                  className="rounded px-2 py-1 text-[12px] w-full"
                  style={{ border: '1px solid var(--border)', background: 'var(--surface)', color: 'var(--text)' }} />
              </label>
            </div>
          )}

          {/* 实时预览 */}
          <div className="mb-3">
            <p className="font-medium mb-1" style={{ color: 'var(--text)' }}>
              转换后预览
              <span className="ml-1 font-normal" style={{ color: 'var(--text-muted)' }}>
                ({previewData.length} 行)
              </span>
            </p>
            <DataPreviewTable data={previewData} />
          </div>

          <div className="flex gap-1.5">
            <Button size="sm" onClick={handleApply}
              disabled={applying || idVars.length === 0 || valueVars.length === 0}
              className="flex-1 h-7 text-[11px]"
              style={{ background: 'var(--brand)', color: '#fff' }}>
              {applying ? '保存中...' : '应用转换'}
            </Button>
            <Button variant="ghost" size="sm" onClick={handleSkip}
              className="h-7 text-[11px]" style={{ color: 'var(--text-muted)' }}>
              保持原格式
            </Button>
          </div>
        </>
      )}
    </div>
  )
}

// ── 主组件 ────────────────────────────────────────────────────────────────
export function FileUploadZone({ allowUpload = true }: { allowUpload?: boolean } = {}) {
  const { state, dispatch } = useAppContext()
  const { activeSessionId, uploadedFile } = state

  const [op, setOp]             = useState<UploadOp>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [clearing, setClearing] = useState(false)
  // 宽表配置面板是否已首次完成（折叠但仍可展开调整）
  const [structureDone, setStructureDone] = useState(false)
  // 注意：structureDone 只控制面板是否"弹出"，面板内部可折叠展开
  const inputRef = useRef<HTMLInputElement>(null)

  const doUpload = useCallback(async (file: File) => {
    if (!activeSessionId) {
      setErrorMsg('请先新建或选择一个对话')
      setOp('error')
      return
    }
    if (!ACCEPTED_EXT.has(getExt(file.name))) {
      setErrorMsg('仅支持 .xlsx / .xls / .csv')
      setOp('error')
      return
    }
    setOp('uploading')
    setErrorMsg(null)
    setStructureDone(false)
    try {
      const res = await uploadFile(file, activeSessionId)
      const info: FileInfo = {
        name:      res.filename,
        rows:      res.rows,
        columns:   res.columns,
        sessionId: activeSessionId,
        preview:   res.preview,
        structure: res.structure,
      }
      dispatch({ type: 'SET_UPLOADED_FILE', file: info })
      setOp('idle')
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : '上传失败，请重试')
      setOp('error')
    }
  }, [activeSessionId, dispatch])

  const onDragOver  = (e: React.DragEvent) => { e.preventDefault(); setOp('dragging') }
  const onDragLeave = () => setOp(prev => prev === 'dragging' ? 'idle' : prev)
  const onDrop      = (e: React.DragEvent) => {
    e.preventDefault()
    setOp('idle')
    const file = e.dataTransfer.files[0]
    if (file) doUpload(file)
  }
  const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) doUpload(file)
    e.target.value = ''
  }

  const handleClear = async () => {
    if (!activeSessionId) return
    setClearing(true)
    try {
      await clearFile(activeSessionId)
    } catch {
      // 接口失败也清除前端状态
    } finally {
      dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId })
      setPreviewOpen(false)
      setStructureDone(false)
      setClearing(false)
    }
  }

  // ── 已上传态 ──────────────────────────────────────────────
  const hasFile = uploadedFile !== null && uploadedFile.sessionId === activeSessionId

  if (hasFile && uploadedFile) {
    const hasPreview  = Array.isArray(uploadedFile.preview) && uploadedFile.preview.length > 0
    const structure   = uploadedFile.structure
    const showConfig  = structure?.needs_attention && !structureDone

    return (
      <div className="flex flex-col gap-1">
        {/* 文件信息行 */}
        <div className="flex items-center gap-2 rounded-md px-3 py-2"
          style={{ background: 'rgba(255,255,255,0.03)' }}>
          <span className="text-base shrink-0">📄</span>
          <div className="flex-1 min-w-0">
            <p className="text-sm font-medium truncate" style={{ color: 'var(--text)' }}>
              {uploadedFile.name}
            </p>
            <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
              {uploadedFile.rows.toLocaleString()} 行 × {uploadedFile.columns} 列
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={handleClear}
            disabled={clearing}
            title="清除文件"
            className="h-7 w-7 p-0 shrink-0 transition-colors"
            style={{ color: 'var(--text-muted)' }}
          >
            {clearing ? '…' : '✕'}
          </Button>
        </div>

        {/* 宽表配置（首次展开，应用后折叠但面板保留可重新展开） */}
        {structure?.needs_attention && activeSessionId && uploadedFile.preview?.[0] && (
          <StructureConfigPanel
            allColumns={Object.keys(uploadedFile.preview[0])}
            rawPreview={uploadedFile.preview as Record<string, unknown>[]}
            structure={structure}
            sessionId={activeSessionId}
            onDone={() => setStructureDone(true)}
          />
        )}

        {/* 数据预览折叠 */}
        {hasPreview && (
          <Collapsible open={previewOpen} onOpenChange={setPreviewOpen}>
            <CollapsibleTrigger asChild>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 w-full justify-between px-2 text-xs"
                style={{ color: 'var(--text-muted)' }}
              >
                <span>数据预览</span>
                <span style={{
                  fontSize: '10px',
                  opacity: 0.6,
                  display: 'inline-block',
                  transform: previewOpen ? 'rotate(180deg)' : 'none',
                  transition: 'transform 0.2s',
                }}>▼</span>
              </Button>
            </CollapsibleTrigger>
            <CollapsibleContent>
              <DataPreviewTable
                data={uploadedFile.preview as Record<string, unknown>[]}
                className="mt-1"
              />
            </CollapsibleContent>
          </Collapsible>
        )}

        {/* 更换文件 */}
        {allowUpload && (
          <>
            <input ref={inputRef} type="file" accept={ACCEPTED} style={{ display: 'none' }} onChange={onInputChange} />
            <Button
              variant="ghost"
              size="sm"
              onClick={() => inputRef.current?.click()}
              className="h-7 w-full text-xs"
              style={{ color: 'var(--text-muted)' }}
            >
              更换文件
            </Button>
          </>
        )}

        {!allowUpload && (
          <div
            className="rounded-md px-2.5 py-2 text-[11px]"
            style={{
              background: 'rgba(255,255,255,0.025)',
              color: 'var(--text-muted)',
              lineHeight: 1.7,
            }}
          >
            上传入口已移动到对话框旁边，这里保留当前文件预览和结构修正。
          </div>
        )}
      </div>
    )
  }

  // ── 上传区域 ─────────────────────────────────────────────
  if (!allowUpload) {
    return (
      <div
        className="rounded-md px-3 py-3"
        style={{
          border: '1px solid var(--layer-border)',
          background: 'rgba(255,255,255,0.02)',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px',
        }}
      >
        <div style={{ color: 'var(--text-bright)', fontSize: '13px', fontWeight: 600 }}>
          在对话框旁上传数据
        </div>
        <div style={{ color: 'var(--text-muted)', fontSize: '12px', lineHeight: 1.7 }}>
          数据上传已经移到聊天输入区。上传后，这里会显示当前会话的数据概览、预览和结构修正入口。
        </div>
      </div>
    )
  }

  const isDragging  = op === 'dragging'
  const isUploading = op === 'uploading'

  return (
    <div className="flex flex-col gap-1.5">
      <input ref={inputRef} type="file" accept={ACCEPTED} style={{ display: 'none' }} onChange={onInputChange} />
      <div
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        onClick={() => !isUploading && inputRef.current?.click()}
        role="button"
        aria-label="上传数据文件"
        className="flex flex-col items-center gap-1.5 rounded-md px-3 py-4 transition-all duration-150"
        style={{
          border:     `1.5px dashed ${isDragging ? 'var(--brand)' : 'var(--border)'}`,
          background: isDragging ? 'var(--brand-light)' : 'transparent',
          cursor:     isUploading ? 'default' : 'pointer',
        }}
      >
        {isUploading ? (
          <>
            <span className="text-xl">⏳</span>
            <span className="text-xs" style={{ color: 'var(--text-muted)' }}>上传中...</span>
          </>
        ) : (
          <>
            <span className="text-xl">{isDragging ? '📂' : '📁'}</span>
            <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>
              {isDragging ? '松开以上传' : '拖拽或点击上传'}
            </span>
            <span className="text-xs" style={{ color: 'var(--text-muted)' }}>.xlsx / .xls / .csv</span>
          </>
        )}
      </div>

      {op === 'error' && errorMsg && (
        <div className="flex items-start gap-1.5 rounded-md px-2.5 py-1.5 text-xs"
          style={{ background: 'rgba(248,113,113,0.08)', border: '1px solid var(--error)', color: 'var(--error)' }}>
          <span>⚠</span>
          <span>{errorMsg}</span>
        </div>
      )}
    </div>
  )
}
