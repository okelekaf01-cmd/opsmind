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
      // 静默失败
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
        padding:        '10px 14px',
        borderRadius:   '10px',
        background:     'var(--newchat-bg)',
        color:          loading ? 'var(--text-muted)' : 'var(--text-bright)',
        border:         '1px solid var(--newchat-border)',
        cursor:         loading ? 'default' : 'pointer',
        fontSize:       '14px',
        fontWeight:     500,
        display:        'flex',
        alignItems:     'center',
        justifyContent: 'center',
        gap:            '7px',
        opacity:        loading ? 0.6 : 1,
        transition:     'background 0.12s, opacity 0.12s',
      }}
    >
      <span style={{ fontSize: '16px', lineHeight: 1, fontWeight: 300, marginTop: '-1px' }}>+</span>
      新建对话
    </button>
  )
}
