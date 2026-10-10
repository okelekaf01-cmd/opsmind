'use client'

import { useRef, useState } from 'react'
import { Check, FileText, Pencil, Trash2, X } from 'lucide-react'
import { usePathname, useRouter } from 'next/navigation'
import { deleteSession, renameSession } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { Session } from '@/types'

interface SessionItemProps {
  session:  Session
  isActive: boolean
  compact?: boolean
}

export function SessionItem({ session, isActive, compact = false }: SessionItemProps) {
  const { dispatch } = useAppContext()
  const router = useRouter()
  const pathname = usePathname()
  const [isEditing,     setIsEditing]     = useState(false)
  const [nameInput,     setNameInput]     = useState(session.name)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [hovered,       setHovered]       = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const handleSelect = () => {
    if (isEditing) return
    dispatch({ type: 'SET_ACTIVE_SESSION', id: session.id })
    if (pathname !== '/chat') router.push(`/chat?session=${encodeURIComponent(session.id)}`)
  }

  const startEdit = (e: React.MouseEvent) => {
    e.stopPropagation()
    setIsEditing(true)
    setNameInput(session.name)
    setTimeout(() => { inputRef.current?.select() }, 0)
  }

  const commitRename = async () => {
    const trimmed = nameInput.trim()
    setIsEditing(false)
    if (!trimmed || trimmed === session.name) { setNameInput(session.name); return }
    try {
      await renameSession(session.id, trimmed)
      dispatch({ type: 'RENAME_SESSION', id: session.id, name: trimmed })
    } catch {
      setNameInput(session.name)
    }
  }

  const handleDelete = async (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!confirmDelete) { setConfirmDelete(true); return }
    try {
      await deleteSession(session.id)
      dispatch({ type: 'DELETE_SESSION', id: session.id })
    } catch {
      setConfirmDelete(false)
    }
  }

  const cancelDelete = (e: React.MouseEvent) => {
    e.stopPropagation()
    setConfirmDelete(false)
  }

  const showActions = (hovered || confirmDelete || (!compact && isActive)) && !isEditing

  // 背景：选中 > hover > 透明
  const bg = isActive
    ? 'var(--session-active-bg)'
    : hovered
    ? 'var(--session-hover-bg)'
    : 'transparent'

  const textColor = isActive ? 'var(--text-bright)' : 'var(--text)'

  return (
    <div
      onClick={handleSelect}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => { setHovered(false); setConfirmDelete(false) }}
      style={{
        padding:      compact ? '7px 9px' : '10px 12px',
        borderRadius: compact ? '9px' : '12px',
        background:   bg,
        cursor:       isEditing ? 'default' : 'pointer',
        display:      'flex',
        alignItems:   'center',
        gap:          '10px',
        transition:   'background 0.12s, transform 0.12s',
        minHeight:    compact ? '34px' : '44px',
        border:       isActive ? '1px solid color-mix(in srgb, var(--brand) 28%, transparent)' : '1px solid transparent',
        boxShadow:    isActive ? 'inset 0 1px 0 rgba(255,255,255,0.03)' : 'none',
      }}
    >
      <span
        style={{
          width:        compact ? '6px' : '8px',
          height:       compact ? '6px' : '8px',
          borderRadius: '999px',
          background:   session.has_file ? 'var(--success)' : isActive ? 'var(--brand)' : 'rgba(255,255,255,0.12)',
          boxShadow:    session.has_file ? '0 0 0 4px rgba(52,211,153,0.08)' : 'none',
          flexShrink:   0,
        }}
      />

      {isEditing ? (
        <input
          ref={inputRef}
          value={nameInput}
          onChange={e => setNameInput(e.target.value)}
          onBlur={commitRename}
          onKeyDown={e => {
            if (e.key === 'Enter')  commitRename()
            if (e.key === 'Escape') { setNameInput(session.name); setIsEditing(false) }
          }}
          onClick={e => e.stopPropagation()}
          autoFocus
          style={{
            flex:         1,
            background:   'var(--card-bg)',
            border:       '1px solid var(--card-border)',
            borderRadius: '8px',
            color:        'var(--text-bright)',
            fontSize:     '14px',
            padding:      '5px 8px',
            outline:      'none',
            minWidth:     0,
          }}
        />
      ) : (
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{
            fontSize:     compact ? '12px' : '13px',
            lineHeight:   '1.35',
            color:        textColor,
            overflow:     'hidden',
            textOverflow: 'ellipsis',
            whiteSpace:   'nowrap',
            minWidth:     0,
            fontWeight:   isActive ? 600 : 500,
          }}>
            {session.name}
          </div>
          {!compact && <div style={{
            display: 'flex',
            alignItems: 'center',
            gap: '6px',
            marginTop: '2px',
            color: 'var(--text-muted)',
            fontSize: '11px',
          }}>
            <span>{new Date(session.created_at).toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' })}</span>
            {session.has_file && (
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                <FileText size={11} />
                数据
              </span>
            )}
          </div>}
        </div>
      )}

      {showActions && (
        <div
          style={{ display: 'flex', gap: '4px', flexShrink: 0 }}
          onClick={e => e.stopPropagation()}
        >
          {confirmDelete ? (
            <>
              <button onClick={handleDelete} title="确认删除" style={actionBtn('var(--error)')}>
                <Check size={13} />
              </button>
              <button onClick={cancelDelete} title="取消" style={actionBtn()}>
                <X size={13} />
              </button>
            </>
          ) : (
            <>
              <button onClick={startEdit} title="重命名" style={actionBtn()}>
                <Pencil size={13} />
              </button>
              <button onClick={handleDelete} title="删除" style={actionBtn()}>
                <Trash2 size={13} />
              </button>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function actionBtn(color = 'var(--text-muted)'): React.CSSProperties {
  return {
    width:        '26px',
    height:       '26px',
    background:   'rgba(255,255,255,0.04)',
    border:       '1px solid rgba(255,255,255,0.06)',
    cursor:       'pointer',
    color,
    padding:      0,
    borderRadius: '8px',
    lineHeight:   1,
    display:      'inline-flex',
    alignItems:   'center',
    justifyContent: 'center',
  }
}
