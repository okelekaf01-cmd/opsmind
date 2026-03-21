'use client'

import { useEffect } from 'react'
import { getSessions } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { NewChatButton }  from './NewChatButton'
import { SessionItem }    from './SessionItem'
import { FileUploadZone } from './FileUploadZone'

interface SidebarProps {
  onClose?: () => void
}

export function Sidebar({ onClose }: SidebarProps = {}) {
  const { state, dispatch } = useAppContext()
  const { sessions, activeSessionId } = state

  // 挂载时拉取会话列表
  useEffect(() => {
    getSessions()
      .then(list => {
        dispatch({ type: 'SET_SESSIONS', sessions: list })
        if (list.length > 0 && !activeSessionId) {
          dispatch({ type: 'SET_ACTIVE_SESSION', id: list[0].id })
        }
      })
      .catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <aside style={{
      width:         '260px',
      flexShrink:    0,
      height:        '100%',
      background:    'var(--surface)',
      borderRight:   '1px solid var(--border)',
      display:       'flex',
      flexDirection: 'column',
      overflow:      'hidden',
    }}>

      {/* Brand */}
      <div style={{
        padding:      '18px 16px 14px',
        borderBottom: '1px solid var(--border)',
        display:      'flex',
        alignItems:   'center',
        gap:          '10px',
        flexShrink:    0,
      }}>
        <span style={{
          width:          '28px',
          height:         '28px',
          borderRadius:   '8px',
          background:     'var(--brand)',
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          fontSize:       '14px',
          flexShrink:      0,
        }}>⚡</span>
        <span style={{
          fontFamily:    'var(--font-red-hat-display)',
          fontWeight:    700,
          fontSize:      '16px',
          color:         'var(--text)',
          letterSpacing: '-0.02em',
          flex:           1,
        }}>OpsMind</span>

        {onClose && (
          <button
            onClick={onClose}
            title="收起侧边栏"
            style={{
              background:   'none',
              border:       'none',
              color:        'var(--text-muted)',
              cursor:       'pointer',
              padding:      '4px',
              lineHeight:   1,
              fontSize:     '16px',
              borderRadius: 'var(--radius)',
              flexShrink:   0,
            }}
          >
            ✕
          </button>
        )}
      </div>

      {/* New Chat */}
      <div style={{ padding: '12px 12px 6px', flexShrink: 0 }}>
        <NewChatButton />
      </div>

      {/* Session List */}
      <div style={{
        flex:          1,
        overflowY:     'auto',
        padding:       '0 8px',
        display:       'flex',
        flexDirection: 'column',
        gap:           '2px',
      }}>
        {sessions.length === 0 && (
          <p style={{
            color:     'var(--text-muted)',
            fontSize:  '12px',
            padding:   '16px 8px',
            textAlign: 'center',
            lineHeight: 1.6,
          }}>
            暂无对话<br />点击「新建对话」开始
          </p>
        )}
        {sessions.map(s => (
          <SessionItem
            key={s.id}
            session={s}
            isActive={s.id === activeSessionId}
          />
        ))}
      </div>

      {/* File Upload */}
      <div style={{
        padding:      '12px',
        borderTop:    '1px solid var(--border)',
        flexShrink:    0,
      }}>
        <p style={{
          fontSize:     '11px',
          color:        'var(--text-muted)',
          marginBottom: '6px',
          fontWeight:   500,
          letterSpacing: '0.04em',
        }}>数据文件</p>
        <FileUploadZone />
      </div>

    </aside>
  )
}
