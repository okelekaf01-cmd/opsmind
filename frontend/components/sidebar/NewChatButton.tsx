'use client'

import { useState } from 'react'
import { Plus } from 'lucide-react'
import { createSession } from '@/lib/api'
import { useAppContext } from '@/lib/context'

export function NewChatButton({
  compact = false,
}: {
  compact?: boolean
} = {}) {
  const { dispatch } = useAppContext()
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleClick = async () => {
    if (loading) return
    setLoading(true)
    setError(null)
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
      setError('创建失败，请重试')
      setTimeout(() => setError(null), 2200)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '6px' }}>
      <button
        onClick={handleClick}
        disabled={loading}
        style={{
          width:          compact ? '32px' : '100%',
          height:         compact ? '32px' : undefined,
          padding:        compact ? 0 : '11px 14px',
          borderRadius:   compact ? '10px' : '12px',
          background:     loading
            ? 'color-mix(in srgb, var(--brand) 20%, var(--surface-high) 80%)'
            : 'linear-gradient(135deg, color-mix(in srgb, var(--brand) 78%, white 10%), color-mix(in srgb, var(--brand) 52%, #10141e 48%))',
          color:          '#fff',
          border:         '1px solid color-mix(in srgb, var(--brand) 42%, transparent)',
          cursor:         loading ? 'default' : 'pointer',
          fontSize:       '14px',
          fontWeight:     600,
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          gap:            compact ? 0 : '8px',
          opacity:        loading ? 0.72 : 1,
          boxShadow:      loading ? 'none' : '0 10px 28px rgba(0,0,0,0.18)',
          transition:     'transform 0.14s, opacity 0.14s, box-shadow 0.14s',
        }}
        title={loading ? '创建中...' : '新建对话'}
      >
        <Plus size={15} strokeWidth={2.25} />
        {!compact && (loading ? '创建中...' : '新建对话')}
      </button>

      {error && !compact && (
        <div
          style={{
            borderRadius: '10px',
            border: '1px solid rgba(248,113,113,0.28)',
            background: 'rgba(248,113,113,0.08)',
            color: 'var(--error)',
            fontSize: '11px',
            padding: '7px 10px',
          }}
        >
          {error}
        </div>
      )}
    </div>
  )
}
