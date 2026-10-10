'use client'

import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { clearFile, uploadFile } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { ArrowUp, ChevronDown, Database, FileClock, FileSpreadsheet, Plus, Square, Upload, X } from 'lucide-react'
import type { QueryMode } from '@/lib/useSSE'

type ModelPreset = 'fast' | 'deep' | 'pro'

const PRESET_OPTIONS: { value: ModelPreset; label: string; sub: string }[] = [
  { value: 'fast', label: '快速模式', sub: '标准分析，10–30 秒' },
  { value: 'deep', label: '深度思考', sub: 'Agent 自主推理，60–120 秒' },
  { value: 'pro',  label: 'Pro 模式',  sub: '旗舰模型，最强推理' },
]

const QUERY_MODE_OPTIONS: { value: QueryMode; label: string; sub: string }[] = [
  { value: 'auto', label: '自动', sub: '沿用现有问答与数据分析路由' },
  { value: 'investigate', label: '数据调查', sub: '明确请求调查 Runtime' },
]

interface MessageInputProps {
  isStreaming:          boolean
  disabled:             boolean
  disabledReason?:      string
  modelPreset:          ModelPreset
  onModelPresetChange:  (val: ModelPreset) => void
  onSend:               (query: string, mode: QueryMode) => void
  onStop:               () => void
  onOpenKnowledgeBase?: () => void
}

interface AgentDraft {
  sessionId: string
  query: string
  mode?: QueryMode
}

export function MessageInput({
  isStreaming,
  disabled,
  disabledReason,
  modelPreset,
  onModelPresetChange,
  onSend,
  onStop,
  onOpenKnowledgeBase,
}: MessageInputProps) {
  const { state, dispatch } = useAppContext()
  const activeSessionId = state.activeSessionId
  const activeFile = activeSessionId ? state.uploadedFiles[activeSessionId] ?? null : null
  const [value, setValue] = useState('')
  const [uploadState, setUploadState] = useState<'idle' | 'uploading' | 'error'>('idle')
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [draggingFile, setDraggingFile] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [modeMenuOpen, setModeMenuOpen] = useState(false)
  const [queryModeMenuOpen, setQueryModeMenuOpen] = useState(false)
  const [queryMode, setQueryMode] = useState<QueryMode>('auto')
  const textareaRef       = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const composerRef = useRef<HTMLDivElement>(null)

  const canSend = value.trim().length > 0 && !isStreaming && !disabled
  const canManageFile = !disabled && !isStreaming && !!activeSessionId
  const recentFiles = useMemo(() => (
    state.sessions
      .map(session => {
        const file = state.uploadedFiles[session.id]
        if (!file) return null
        return {
          sessionId: session.id,
          sessionName: session.name,
          fileName: file.name,
          rows: file.rows,
          columns: file.columns,
          isActive: session.id === activeSessionId,
        }
      })
      .filter((item): item is NonNullable<typeof item> => item !== null)
      .slice(0, 4)
  ), [state.sessions, state.uploadedFiles, activeSessionId])

  useEffect(() => {
    if (!activeSessionId) return
    const raw = sessionStorage.getItem('opsmind-agent-draft')
    if (!raw) return
    try {
      const draft = JSON.parse(raw) as AgentDraft
      if (draft.sessionId !== activeSessionId || typeof draft.query !== 'string') return
      setValue(draft.query)
      setQueryMode(draft.mode === 'investigate' ? 'investigate' : 'auto')
      sessionStorage.removeItem('opsmind-agent-draft')
      requestAnimationFrame(() => textareaRef.current?.focus())
    } catch {
      sessionStorage.removeItem('opsmind-agent-draft')
    }
  }, [activeSessionId])

  useEffect(() => {
    if (!menuOpen && !modeMenuOpen && !queryModeMenuOpen) return

    const handlePointerDown = (event: MouseEvent) => {
      if (composerRef.current?.contains(event.target as Node)) return
      setMenuOpen(false)
      setModeMenuOpen(false)
      setQueryModeMenuOpen(false)
    }

    window.addEventListener('mousedown', handlePointerDown)
    return () => window.removeEventListener('mousedown', handlePointerDown)
  }, [menuOpen, modeMenuOpen, queryModeMenuOpen])

  const handleSend = () => {
    if (!canSend) return
    const q = value.trim()
    setValue('')
    setMenuOpen(false)
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
    onSend(q, queryMode)
  }

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSend()
    }
  }

  const handleChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value)
    const el = e.target
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }

  const handlePickFile = async (file: File) => {
    if (!activeSessionId) {
      setUploadState('error')
      setUploadError('请先选择或新建一个对话')
      return
    }

    setUploadState('uploading')
    setUploadError(null)
    setMenuOpen(false)
    try {
      const res = await uploadFile(file, activeSessionId)
      dispatch({
        type: 'SET_UPLOADED_FILE',
        file: {
          name: res.filename,
          rows: res.rows,
          columns: res.columns,
          sessionId: activeSessionId,
          preview: res.preview,
          structure: res.structure,
        },
      })
      setUploadState('idle')
    } catch (error) {
      setUploadState('error')
      setUploadError(error instanceof Error ? error.message : '上传失败，请重试')
    }
  }

  const handleFileInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      void handlePickFile(file)
    }
    e.target.value = ''
  }

  const handleClearFile = async () => {
    if (!activeSessionId) return
    try {
      await clearFile(activeSessionId)
    } catch {
      // 即使后端清除失败，也优先同步前端状态，避免用户被卡住
    } finally {
      dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId })
      setUploadError(null)
      setUploadState('idle')
    }
  }

  const handleKnowledgeBaseAction = () => {
    setMenuOpen(false)
    if (onOpenKnowledgeBase) {
      onOpenKnowledgeBase()
      return
    }
    setValue(prev => prev.trim() ? prev : '请从公司知识库中帮我查询：')
    requestAnimationFrame(() => textareaRef.current?.focus())
  }

  const handleRecentFileAction = (sessionId: string) => {
    setMenuOpen(false)
    if (sessionId !== activeSessionId) {
      dispatch({ type: 'SET_ACTIVE_SESSION', id: sessionId })
    }
    requestAnimationFrame(() => textareaRef.current?.focus())
  }

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    if (!canManageFile) return
    e.preventDefault()
    setDraggingFile(true)
  }

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    if (e.currentTarget.contains(e.relatedTarget as Node | null)) return
    setDraggingFile(false)
  }

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    if (!canManageFile) return
    e.preventDefault()
    setDraggingFile(false)
    const file = e.dataTransfer.files?.[0]
    if (file) {
      void handlePickFile(file)
    }
  }

  const placeholder = disabled
    ? (disabledReason ?? '请先选择或新建一个对话')
    : isStreaming
    ? '正在思考中...'
    : '有问题，尽管问'

  return (
    <div style={{
      padding:    '12px 24px 24px',
      background: 'var(--bg)',
      flexShrink: 0,
    }}>
      <div ref={composerRef} style={{ maxWidth: '860px', margin: '0 auto', position: 'relative' }}>
        <input
          ref={fileInputRef}
          type="file"
          accept=".xlsx,.xls,.csv"
          style={{ display: 'none' }}
          onChange={handleFileInputChange}
        />

        <div style={{
          display: 'flex',
          flexDirection: 'column',
          gap: '10px',
        }}>
          {menuOpen && (
            <div style={{
              position: 'absolute',
              left: '0',
              bottom: 'calc(100% + 14px)',
              width: 'min(420px, calc(100vw - 48px))',
              borderRadius: '24px',
              background: 'var(--surface)',
              border: '1px solid var(--input-border)',
              boxShadow: '0 26px 80px rgba(0,0,0,0.12)',
              padding: '12px',
              zIndex: 20,
            }}>

              {/* 操作面板 */}
              <>
                <button
                    onClick={() => fileInputRef.current?.click()}
                    disabled={!canManageFile}
                    style={menuItemStyle(canManageFile)}
                  >
                    <div style={menuItemIconStyle}>
                      <Upload size={18} />
                    </div>
                    <div style={{ flex: 1, textAlign: 'left' }}>
                      <div style={menuItemTitleStyle}>上传数据文件</div>
                      <div style={menuItemSubtitleStyle}>Excel / CSV，附带到当前对话</div>
                    </div>
                  </button>

                  <div style={{ padding: '10px 6px 8px' }}>
                    <div style={{
                      color: 'var(--text-muted)',
                      fontSize: '11px',
                      fontWeight: 700,
                      letterSpacing: '0.08em',
                      textTransform: 'uppercase',
                    }}>
                      近期文件
                    </div>
                  </div>

                  {recentFiles.length > 0 ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '4px' }}>
                      {recentFiles.map(file => (
                        <button
                          key={`${file.sessionId}:${file.fileName}`}
                          onClick={() => handleRecentFileAction(file.sessionId)}
                          style={menuItemStyle(true)}
                        >
                          <div style={menuItemIconStyle}>
                            <FileClock size={18} />
                          </div>
                          <div style={{ flex: 1, minWidth: 0, textAlign: 'left' }}>
                            <div style={{
                              ...menuItemTitleStyle,
                              whiteSpace: 'nowrap',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                            }}>
                              {file.fileName}
                            </div>
                            <div style={menuItemSubtitleStyle}>
                              {file.isActive ? '当前对话' : file.sessionName} · {file.rows.toLocaleString()} 行 × {file.columns} 列
                            </div>
                          </div>
                        </button>
                      ))}
                    </div>
                  ) : (
                    <div style={{
                      padding: '8px 10px 10px',
                      color: 'var(--text-muted)',
                      fontSize: '12px',
                      lineHeight: 1.6,
                    }}>
                      暂时还没有近期数据文件。上传一份表格后，它会出现在这里。
                    </div>
                  )}

                  <div style={{
                    margin: '10px 2px',
                    height: '1px',
                    background: 'var(--layer-border)',
                  }} />

                  <button
                    onClick={handleKnowledgeBaseAction}
                    style={{
                      ...menuItemStyle(true),
                      background: 'color-mix(in srgb, var(--surface-high) 88%, transparent)',
                    }}
                  >
                    <div style={menuItemIconStyle}>
                      <Database size={18} />
                    </div>
                    <div style={{ flex: 1, textAlign: 'left' }}>
                      <div style={menuItemTitleStyle}>公司知识库</div>
                      <div style={menuItemSubtitleStyle}>从制度、流程和规则开始问</div>
                    </div>
                  </button>
              </>
            </div>
          )}

          {(activeFile || uploadError) && (
            <div style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: '10px',
              flexWrap: 'wrap',
            }}>
              {activeFile && (
                <div style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '10px',
                  minWidth: 0,
                  maxWidth: '100%',
                  padding: '9px 12px',
                  borderRadius: '999px',
                  background: 'color-mix(in srgb, var(--surface) 84%, transparent)',
                  border: '1px solid var(--input-border)',
                  boxShadow: '0 10px 30px rgba(0,0,0,0.04)',
                }}>
                  <div style={{
                    width: '28px',
                    height: '28px',
                    borderRadius: '999px',
                    background: 'color-mix(in srgb, var(--brand) 12%, transparent)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    color: 'var(--brand)',
                    flexShrink: 0,
                  }}>
                    <FileSpreadsheet size={14} />
                  </div>
                  <div style={{ minWidth: 0 }}>
                    <div style={{
                      color: 'var(--text-bright)',
                      fontSize: '13px',
                      fontWeight: 600,
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}>
                      {activeFile.name}
                    </div>
                    <div style={{ color: 'var(--text-muted)', fontSize: '11px', marginTop: '2px' }}>
                      仅当前对话生效 · {activeFile.rows.toLocaleString()} 行 × {activeFile.columns} 列
                    </div>
                  </div>
                  <button
                    onClick={() => void handleClearFile()}
                    disabled={!canManageFile || uploadState === 'uploading'}
                    title={canManageFile ? '移除当前数据文件' : disabledReason}
                    style={{
                      width: '28px',
                      height: '28px',
                      borderRadius: '999px',
                      border: '1px solid var(--input-border)',
                      background: 'transparent',
                      color: 'var(--text-muted)',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      cursor: canManageFile ? 'pointer' : 'default',
                      opacity: canManageFile ? 1 : 0.55,
                      flexShrink: 0,
                    }}
                  >
                    <X size={14} />
                  </button>
                </div>
              )}

              {uploadError && (
                <div style={{
                padding: '0 4px',
                  color: 'var(--error)',
                  fontSize: '12px',
                  lineHeight: 1.6,
                }}>
                  {uploadError}
                </div>
              )}
            </div>
          )}

          {/* Gemini 风格卡片容器：textarea 上、工具栏下 */}
          <div
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            style={{
              background: draggingFile
                ? 'color-mix(in srgb, var(--brand) 5%, var(--surface))'
                : 'var(--surface)',
              border: draggingFile
                ? '1px solid color-mix(in srgb, var(--brand) 40%, transparent)'
                : '1px solid var(--input-border)',
              borderRadius: '28px',
              boxShadow: '0 2px 16px rgba(0,0,0,0.06)',
              transition: 'border-color 0.18s ease, background 0.18s ease',
            }}
          >
            {/* 文本区 */}
            <textarea
              ref={textareaRef}
              data-opsmind-message-input
              value={value}
              onChange={handleChange}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              disabled={disabled || isStreaming}
              rows={1}
              style={{
                display: 'block',
                width: '100%',
                background: 'none',
                border: 'none',
                outline: 'none',
                color: 'var(--text-bright)',
                fontSize: '16px',
                lineHeight: '1.6',
                resize: 'none',
                minHeight: '52px',
                maxHeight: '200px',
                overflow: 'auto',
                fontFamily: 'var(--font-inter)',
                padding: '16px 20px 8px',
                boxSizing: 'border-box',
              }}
            />

            {/* 工具栏 */}
            <div style={{
              display:        'flex',
              alignItems:     'center',
              justifyContent: 'space-between',
              padding:        '8px 12px 12px',
            }}>
              {/* 左侧：+ 按钮 */}
              <button
                onClick={() => setMenuOpen(prev => !prev)}
                disabled={!activeSessionId}
                title={activeSessionId ? '打开快捷菜单' : disabledReason}
                style={{
                  width:      '36px',
                  height:     '36px',
                  borderRadius: '999px',
                  border:     'none',
                  background: menuOpen
                    ? 'color-mix(in srgb, var(--surface-high) 88%, transparent)'
                    : 'transparent',
                  color:      draggingFile ? 'var(--brand)' : 'var(--text-muted)',
                  display:    'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor:     activeSessionId ? 'pointer' : 'default',
                  opacity:    activeSessionId ? 1 : 0.4,
                  transition: 'background 0.15s ease',
                  flexShrink: 0,
                }}
              >
                <Plus size={20} />
              </button>

              {/* 右侧：调查模式、模型预设 + 发送/停止 */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                <div style={{ position: 'relative' }}>
                  <button
                    onClick={() => !isStreaming && setQueryModeMenuOpen(prev => !prev)}
                    disabled={isStreaming}
                    title={`当前任务模式：${QUERY_MODE_OPTIONS.find(o => o.value === queryMode)?.label ?? '自动'}`}
                    style={{
                      display: 'flex', alignItems: 'center', gap: '4px', padding: '6px 10px', borderRadius: '999px',
                      border: queryMode === 'investigate' ? '1px solid color-mix(in srgb, var(--brand) 40%, transparent)' : '1px solid var(--layer-border)',
                      background: queryMode === 'investigate' ? 'color-mix(in srgb, var(--brand) 8%, transparent)' : 'transparent',
                      color: queryMode === 'investigate' ? 'var(--brand)' : 'var(--text)', cursor: isStreaming ? 'default' : 'pointer',
                      opacity: isStreaming ? 0.4 : 1, fontSize: '13px', fontWeight: 600, lineHeight: 1, whiteSpace: 'nowrap',
                    }}
                  >
                    <span>{QUERY_MODE_OPTIONS.find(o => o.value === queryMode)?.label ?? '自动'}</span><ChevronDown size={13} />
                  </button>
                  {queryModeMenuOpen && (
                    <div style={{ position: 'absolute', right: 0, bottom: 'calc(100% + 8px)', width: '228px', borderRadius: '16px', background: 'var(--surface)', border: '1px solid var(--input-border)', boxShadow: '0 8px 32px rgba(0,0,0,0.16)', padding: '6px', zIndex: 30 }}>
                      {QUERY_MODE_OPTIONS.map(opt => {
                        const active = queryMode === opt.value
                        return <button key={opt.value} onClick={() => { setQueryMode(opt.value); setQueryModeMenuOpen(false) }} style={{ width: '100%', padding: '9px 12px', borderRadius: '10px', border: 'none', background: active ? 'color-mix(in srgb, var(--brand) 8%, transparent)' : 'transparent', cursor: 'pointer', textAlign: 'left' }}>
                          <div style={{ color: active ? 'var(--brand)' : 'var(--text-bright)', fontSize: '14px', fontWeight: active ? 600 : 500 }}>{opt.label}</div>
                          <div style={{ color: 'var(--text-muted)', fontSize: '12px', marginTop: '2px', lineHeight: 1.4 }}>{opt.sub}</div>
                        </button>
                      })}
                    </div>
                  )}
                </div>
                {/* 模式切换下拉 */}
                <div style={{ position: 'relative' }}>
                  <button
                    onClick={() => !isStreaming && setModeMenuOpen(prev => !prev)}
                    disabled={isStreaming}
                    title={`当前：${PRESET_OPTIONS.find(o => o.value === modelPreset)?.label ?? '快速模式'}`}
                    style={{
                      display:      'flex',
                      alignItems:   'center',
                      gap:          '4px',
                      padding:      '6px 12px',
                      borderRadius: '999px',
                      border:       modelPreset !== 'fast'
                        ? '1px solid color-mix(in srgb, var(--brand) 40%, transparent)'
                        : '1px solid var(--layer-border)',
                      background:   modelPreset !== 'fast'
                        ? 'color-mix(in srgb, var(--brand) 8%, transparent)'
                        : 'transparent',
                      color:        modelPreset !== 'fast' ? 'var(--brand)' : 'var(--text)',
                      cursor:       isStreaming ? 'default' : 'pointer',
                      opacity:      isStreaming ? 0.4 : 1,
                      fontSize:     '14px',
                      fontWeight:   500,
                      lineHeight:   1,
                      whiteSpace:   'nowrap',
                      transition:   'background 0.15s ease, border-color 0.15s ease, color 0.15s ease',
                    }}
                  >
                    <span>{PRESET_OPTIONS.find(o => o.value === modelPreset)?.label ?? '快速模式'}</span>
                    <ChevronDown size={13} strokeWidth={2} style={{
                      transform:  modeMenuOpen ? 'rotate(180deg)' : 'rotate(0deg)',
                      transition: 'transform 0.15s ease',
                      opacity:    0.6,
                    }} />
                  </button>

                  {modeMenuOpen && (
                    <div style={{
                      position:       'absolute',
                      right:          0,
                      bottom:         'calc(100% + 8px)',
                      width:          '210px',
                      borderRadius:   '16px',
                      background:     'var(--surface)',
                      border:         '1px solid var(--input-border)',
                      boxShadow:      '0 8px 32px rgba(0,0,0,0.16)',
                      padding:        '6px',
                      zIndex:         30,
                    }}>
                      {PRESET_OPTIONS.map(opt => {
                        const active = modelPreset === opt.value
                        return (
                          <button
                            key={opt.value}
                            onClick={() => { onModelPresetChange(opt.value); setModeMenuOpen(false) }}
                            style={{
                              width:          '100%',
                              display:        'flex',
                              alignItems:     'center',
                              justifyContent: 'space-between',
                              gap:            '8px',
                              padding:        '9px 12px',
                              borderRadius:   '10px',
                              border:         'none',
                              background:     active ? 'color-mix(in srgb, var(--brand) 8%, transparent)' : 'transparent',
                              cursor:         'pointer',
                              textAlign:      'left',
                            }}
                          >
                            <div>
                              <div style={{
                                color:      active ? 'var(--brand)' : 'var(--text-bright)',
                                fontSize:   '14px',
                                fontWeight: active ? 600 : 500,
                                lineHeight: 1.3,
                              }}>
                                {opt.label}
                              </div>
                              <div style={{
                                color:      'var(--text-muted)',
                                fontSize:   '12px',
                                marginTop:  '2px',
                                lineHeight: 1.4,
                              }}>
                                {opt.sub}
                              </div>
                            </div>
                            {active && (
                              <div style={{
                                width:          '18px',
                                height:         '18px',
                                borderRadius:   '999px',
                                background:     'var(--brand)',
                                flexShrink:     0,
                                display:        'flex',
                                alignItems:     'center',
                                justifyContent: 'center',
                              }}>
                                <svg width="10" height="10" viewBox="0 0 10 10" fill="none">
                                  <path d="M2 5l2.5 2.5L8 2.5" stroke="white" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round"/>
                                </svg>
                              </div>
                            )}
                          </button>
                        )
                      })}
                    </div>
                  )}
                </div>

                {/* 发送 / 停止 */}
                {isStreaming ? (
                  <button
                    onClick={onStop}
                    title="停止生成"
                    style={{
                      flexShrink:     0,
                      width:          '36px',
                      height:         '36px',
                      borderRadius:   '999px',
                      background:     'rgba(248,113,113,0.12)',
                      border:         '1px solid rgba(248,113,113,0.24)',
                      color:          'var(--error)',
                      cursor:         'pointer',
                      display:        'flex',
                      alignItems:     'center',
                      justifyContent: 'center',
                    }}
                  >
                    <Square size={14} fill="currentColor" />
                  </button>
                ) : (
                  <button
                    onClick={handleSend}
                    disabled={!canSend}
                    title="发送（Enter）"
                    style={{
                      flexShrink:     0,
                      width:          '36px',
                      height:         '36px',
                      borderRadius:   '999px',
                      background:     canSend ? 'var(--text-bright)' : 'rgba(255,255,255,0.08)',
                      border:         'none',
                      color:          canSend ? 'var(--bg)' : 'var(--text-subtle)',
                      cursor:         canSend ? 'pointer' : 'default',
                      display:        'flex',
                      alignItems:     'center',
                      justifyContent: 'center',
                      transition:     'background 0.18s ease, color 0.18s ease',
                    }}
                  >
                    <ArrowUp size={16} />
                  </button>
                )}
              </div>
            </div>
          </div>

        </div>
      </div>
    </div>
  )
}

const menuItemStyle = (enabled: boolean): CSSProperties => ({
  width: '100%',
  border: 'none',
  background: 'transparent',
  borderRadius: '16px',
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  padding: '12px 10px',
  cursor: enabled ? 'pointer' : 'default',
  opacity: enabled ? 1 : 0.48,
})

const menuItemIconStyle: CSSProperties = {
  width: '34px',
  height: '34px',
  borderRadius: '999px',
  background: 'color-mix(in srgb, var(--surface-high) 82%, transparent)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  color: 'var(--text-bright)',
  flexShrink: 0,
}

const menuItemTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontSize: '15px',
  fontWeight: 600,
}

const menuItemSubtitleStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '12px',
  marginTop: '2px',
  lineHeight: 1.5,
}
