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
  const [isEditing,      setIsEditing]      = useState(false)
  const [nameInput,      setNameInput]      = useState(session.name)
  const [confirmDelete,  setConfirmDelete]  = useState(false)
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

  return (
    <div
      onClick={handleSelect}
      style={{
        padding:      '7px 10px',
        borderRadius: 'var(--radius)',
        background:   isActive ? 'var(--brand-light)' : 'transparent',
        border:       `1px solid ${isActive ? 'rgba(139,83,255,0.25)' : 'transparent'}`,
        cursor:       isEditing ? 'default' : 'pointer',
        display:      'flex',
        alignItems:   'center',
        gap:          '6px',
        transition:   'background 0.1s',
      }}
    >
      <span style={{ fontSize: '13px', flexShrink: 0 }}>💬</span>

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
            background:   'var(--surface-high)',
            border:       '1px solid var(--brand)',
            borderRadius: '4px',
            color:        'var(--text)',
            fontSize:     '13px',
            padding:      '2px 6px',
            outline:      'none',
            minWidth:     0,
          }}
        />
      ) : (
        <span style={{
          flex:         1,
          fontSize:     '13px',
          color:        isActive ? 'var(--text)' : 'var(--text-muted)',
          overflow:     'hidden',
          textOverflow: 'ellipsis',
          whiteSpace:   'nowrap',
          minWidth:     0,
        }}>
          {session.name}
        </span>
      )}

      {!isEditing && (
        <div
          style={{ display: 'flex', gap: '2px', flexShrink: 0 }}
          onClick={e => e.stopPropagation()}
        >
          {confirmDelete ? (
            <>
              <button onClick={handleDelete}  title="确认删除" style={actionBtn('#F87171')}>确认</button>
              <button onClick={cancelDelete}  title="取消"     style={actionBtn()}>取消</button>
            </>
          ) : (
            <>
              <button onClick={startEdit}     title="重命名"   style={actionBtn()}>✎</button>
              <button onClick={handleDelete}  title="删除"     style={actionBtn()}>✕</button>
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
    padding:      '2px 4px',
    borderRadius: '4px',
    lineHeight:   1,
  }
}
