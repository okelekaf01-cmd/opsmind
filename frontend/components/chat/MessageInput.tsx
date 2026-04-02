'use client'

import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { clearFile, uploadFile } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { fetchSkills, renderSkillPrompt } from '@/lib/skills'
import type { SkillDef } from '@/lib/skills'
import { SkillPicker } from '@/components/chat/SkillPicker'
import { ArrowUp, Database, FileClock, FileSpreadsheet, Plus, Sparkles, Square, Upload, X } from 'lucide-react'

interface MessageInputProps {
  isStreaming: boolean
  disabled:    boolean
  disabledReason?: string
  onSend:      (query: string) => void
  onStop:      () => void
  onOpenKnowledgeBase?: () => void
}

export function MessageInput({
  isStreaming,
  disabled,
  disabledReason,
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
  const [menuTab, setMenuTab] = useState<'actions' | 'skills'>('actions')
  const [skills, setSkills] = useState<SkillDef[]>([])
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

  // 加载 Skill 列表（懒加载，只在首次打开菜单时）
  const skillsLoadedRef = useRef(false)
  useEffect(() => {
    if (!menuOpen || skillsLoadedRef.current) return
    skillsLoadedRef.current = true
    fetchSkills().then(setSkills).catch(() => {/* 加载失败静默，不影响主功能 */})
  }, [menuOpen])

  useEffect(() => {
    if (!menuOpen) return

    const handlePointerDown = (event: MouseEvent) => {
      if (composerRef.current?.contains(event.target as Node)) return
      setMenuOpen(false)
    }

    window.addEventListener('mousedown', handlePointerDown)
    return () => window.removeEventListener('mousedown', handlePointerDown)
  }, [menuOpen])

  const handleSend = () => {
    if (!canSend) return
    const q = value.trim()
    setValue('')
    setMenuOpen(false)
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
    onSend(q)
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
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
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

              {/* Tab 切换：操作 / 快捷分析 */}
              <div style={{
                display: 'flex',
                gap: '4px',
                marginBottom: '10px',
                background: 'var(--bg)',
                borderRadius: '12px',
                padding: '3px',
              }}>
                {(['actions', 'skills'] as const).map(tab => (
                  <button
                    key={tab}
                    onClick={() => setMenuTab(tab)}
                    style={{
                      flex: 1,
                      padding: '7px 0',
                      borderRadius: '9px',
                      border: 'none',
                      background: menuTab === tab ? 'var(--surface)' : 'transparent',
                      color: menuTab === tab ? 'var(--text-bright)' : 'var(--text-muted)',
                      fontSize: '13px',
                      fontWeight: menuTab === tab ? 600 : 400,
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      gap: '5px',
                      transition: 'background 0.12s ease, color 0.12s ease',
                      boxShadow: menuTab === tab ? '0 1px 4px rgba(0,0,0,0.08)' : 'none',
                    }}
                  >
                    {tab === 'actions' ? <Upload size={13} /> : <Sparkles size={13} />}
                    {tab === 'actions' ? '操作' : '快捷分析'}
                  </button>
                ))}
              </div>

              {/* 操作面板 */}
              {menuTab === 'actions' && (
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
              )}

              {/* 快捷分析面板 */}
              {menuTab === 'skills' && (
                <SkillPicker
                  skills={skills}
                  hasFile={!!activeFile}
                  disabled={!canSend && !activeFile}
                  onSend={query => {
                    setMenuOpen(false)
                    onSend(query)
                  }}
                  onClose={() => setMenuOpen(false)}
                />
              )}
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

          <div
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
            style={{
              display: 'flex',
              gap: '10px',
              alignItems: 'flex-end',
              background: draggingFile
                ? 'color-mix(in srgb, var(--brand) 8%, var(--surface))'
                : 'var(--surface)',
              border: draggingFile
                ? '1px solid color-mix(in srgb, var(--brand) 42%, transparent)'
                : '1px solid var(--input-border)',
              borderRadius: '999px',
              padding: '12px 14px 12px 12px',
              boxShadow: '0 12px 42px rgba(0,0,0,0.06)',
              transition: 'border-color 0.18s ease, background 0.18s ease, transform 0.18s ease',
              transform: draggingFile ? 'translateY(-1px)' : 'translateY(0)',
            }}
          >
            <button
              onClick={() => setMenuOpen(prev => !prev)}
              disabled={!activeSessionId}
              title={activeSessionId ? '打开快捷菜单' : disabledReason}
              style={{
                flexShrink: 0,
                width: '40px',
                height: '40px',
                borderRadius: '999px',
                border: 'none',
                background: draggingFile
                  ? 'color-mix(in srgb, var(--brand) 14%, transparent)'
                  : menuOpen
                  ? 'color-mix(in srgb, var(--surface-high) 88%, transparent)'
                  : 'transparent',
                color: draggingFile ? 'var(--brand)' : 'var(--text-bright)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                cursor: activeSessionId ? 'pointer' : 'default',
                opacity: activeSessionId ? 1 : 0.5,
                transition: 'background 0.15s ease, color 0.15s ease',
              }}
            >
              <Plus size={22} />
            </button>

            <textarea
              ref={textareaRef}
              value={value}
              onChange={handleChange}
              onKeyDown={handleKeyDown}
              placeholder={placeholder}
              disabled={disabled || isStreaming}
              rows={1}
              style={{
                flex: 1,
                background: 'none',
                border: 'none',
                outline: 'none',
                color: 'var(--text-bright)',
                fontSize: '17px',
                lineHeight: '1.6',
                resize: 'none',
                minHeight: '28px',
                maxHeight: '180px',
                overflow: 'auto',
                fontFamily: 'var(--font-inter)',
                padding: '6px 0 6px 2px',
              }}
            />

            {isStreaming ? (
              <button
                onClick={onStop}
                title="停止生成"
                style={{
                  flexShrink: 0,
                  width: '48px',
                  height: '48px',
                  borderRadius: '999px',
                  background: 'rgba(248,113,113,0.12)',
                  border: '1px solid rgba(248,113,113,0.24)',
                  color: 'var(--error)',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transition: 'transform 0.15s ease, background 0.15s ease',
                }}
              >
                <Square size={16} fill="currentColor" />
              </button>
            ) : (
              <button
                onClick={handleSend}
                disabled={!canSend}
                title="发送（Enter）"
                style={{
                  flexShrink: 0,
                  width: '48px',
                  height: '48px',
                  borderRadius: '999px',
                  background: canSend ? 'var(--text-bright)' : 'rgba(255,255,255,0.08)',
                  border: 'none',
                  color: canSend ? 'var(--bg)' : 'var(--text-subtle)',
                  cursor: canSend ? 'pointer' : 'default',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  transition: 'background 0.18s ease, color 0.18s ease, transform 0.18s ease',
                  transform: canSend ? 'translateY(0)' : 'translateY(1px)',
                }}
              >
                <ArrowUp size={18} />
              </button>
            )}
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
