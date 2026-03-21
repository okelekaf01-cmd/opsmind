'use client'

import { useState } from 'react'
import { createSession } from '@/lib/api'
import { useAppContext } from '@/lib/context'

export function NewChatButton() {
  const { dispatch } = useAppContext()
  const [loading, setLoading] = useState(false)

  const handleClick = async () => {
    if (loading) return
    setLoading(true)
    try {
      const res = await createSession()
      dispatch({
        type: 'ADD_SESSION',
        session: {
          id:         res.session_id,
          name:       res.name,
          created_at: new Date().toISOString(),
          has_file:   false,
        },
      })
      dispatch({ type: 'SET_ACTIVE_SESSION', id: res.session_id })
    } catch {
      // 静默失败，Sidebar 层不做全局 toast（P2 范围内）
    } finally {
      setLoading(false)
    }
  }

  return (
    <button
      onClick={handleClick}
      disabled={loading}
      style={{
        width:          '100%',
        padding:        '9px 12px',
        borderRadius:   'var(--radius)',
        background:     loading ? 'var(--brand-hover)' : 'var(--brand)',
        color:          '#fff',
        border:         'none',
        cursor:         loading ? 'default' : 'pointer',
        fontSize:       '13px',
        fontWeight:     500,
        display:        'flex',
        alignItems:     'center',
        justifyContent: 'center',
        gap:            '6px',
        opacity:        loading ? 0.75 : 1,
        transition:     'background 0.15s, opacity 0.15s',
      }}
    >
      <span style={{ fontSize: '16px', lineHeight: 1 }}>+</span>
      新建对话
    </button>
  )
}
