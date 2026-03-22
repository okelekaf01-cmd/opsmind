'use client'

import { useRef, useState } from 'react'
import { deleteSession, renameSession } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { Session } from '@/types'

interface SessionItemProps {
  session:  Session
  isActive: boolean
}

export function SessionItem({ session, isActive }: SessionItemProps) {
  const { dispatch } = useAppContext()
  const [isEditing,     setIsEditing]     = useState(false)
  const [nameInput,     setNameInput]     = useState(session.name)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [hovered,       setHovered]       = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const handleSelect = () => {
    if (!isEditing) dispatch({ type: 'SET_ACTIVE_SESSION', id: session.id })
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

  const showActions = (hovered || confirmDelete) && !isEditing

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
        padding:      '9px 14px',
        borderRadius: '10px',
        background:   bg,
        cursor:       isEditing ? 'default' : 'pointer',
        display:      'flex',
        alignItems:   'center',
        gap:          '8px',
        transition:   'background 0.1s',
        minHeight:    '38px',
      }}
    >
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
            borderRadius: '6px',
            color:        '#e4e4e7',
            fontSize:     '14px',
            padding:      '3px 8px',
            outline:      'none',
            minWidth:     0,
          }}
        />
      ) : (
        <span style={{
          flex:         1,
          fontSize:     '14px',
          lineHeight:   '1.45',
          color:        textColor,
          overflow:     'hidden',
          textOverflow: 'ellipsis',
          whiteSpace:   'nowrap',
          minWidth:     0,
          fontWeight:   isActive ? 500 : 400,
        }}>
          {session.name}
        </span>
      )}

      {showActions && (
        <div
          style={{ display: 'flex', gap: '1px', flexShrink: 0 }}
          onClick={e => e.stopPropagation()}
        >
          {confirmDelete ? (
            <>
              <button onClick={handleDelete} title="确认删除" style={actionBtn('var(--error)')}>确认</button>
              <button onClick={cancelDelete} title="取消"     style={actionBtn()}>取消</button>
            </>
          ) : (
            <>
              <button onClick={startEdit}    title="重命名"   style={actionBtn()}>✎</button>
              <button onClick={handleDelete} title="删除"     style={actionBtn()}>✕</button>
            </>
          )}
        </div>
      )}
    </div>
  )
}

function actionBtn(color = 'var(--text-muted)'): React.CSSProperties {
  return {
    background:   'none',
    border:       'none',
    cursor:       'pointer',
    color,
    fontSize:     '12px',
    padding:      '2px 5px',
    borderRadius: '4px',
    lineHeight:   1,
  }
}
