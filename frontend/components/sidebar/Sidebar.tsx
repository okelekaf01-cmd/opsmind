'use client'

import { useEffect, useRef } from 'react'
import { getSessions, getFileInfo } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { FileInfo } from '@/types'
import { Separator } from '@/components/ui/separator'
import { NewChatButton }        from './NewChatButton'
import { SessionItem }          from './SessionItem'
import { FileUploadZone }       from './FileUploadZone'
import { SidebarChartSettings } from './SidebarChartSettings'
import { SidebarSessionTools }  from './SidebarSessionTools'
import { SidebarSystemStatus }  from './SidebarSystemStatus'
import { ThemeToggle }          from '@/components/ui/ThemeToggle'

interface SidebarProps {
  onClose?: () => void
}

export function Sidebar({ onClose }: SidebarProps = {}) {
  const { state, dispatch } = useAppContext()
  const { sessions, activeSessionId, uploadedFile, uploadedFiles } = state
  const restoringSessions = useRef<Set<string>>(new Set())

  // 初始加载会话列表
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

  // 切换会话时恢复文件状态（刷新后或切换时）
  useEffect(() => {
    if (!activeSessionId) return
    const session = sessions.find(s => s.id === activeSessionId)
    if (!session?.has_file) return
    if (uploadedFiles[activeSessionId] || uploadedFile?.sessionId === activeSessionId) return
    if (restoringSessions.current.has(activeSessionId)) return
    restoringSessions.current.add(activeSessionId)

    getFileInfo(activeSessionId)
      .then(res => {
        const info: FileInfo = {
          name:      res.filename,
          rows:      res.rows,
          columns:   res.columns,
          sessionId: activeSessionId,
          preview:   res.preview,
          structure: res.structure,
        }
        dispatch({ type: 'SET_UPLOADED_FILE', file: info })
      })
      .catch(() => {
        dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId })
      })
      .finally(() => {
        restoringSessions.current.delete(activeSessionId)
      })
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSessionId, sessions, uploadedFiles, uploadedFile])

  return (
    <aside style={{
      width:         '288px',
      flexShrink:    0,
      height:        '100%',
      background:    'var(--surface)',
      borderRight:   '1px solid var(--layer-border)',
      display:       'flex',
      flexDirection: 'column',
      overflow:      'hidden',
    }}>

      {/* Brand */}
      <div style={{
        padding:    '20px 18px 14px',
        display:    'flex',
        alignItems: 'center',
        gap:        '10px',
        flexShrink: 0,
      }}>
        <span style={{
          width:          '26px',
          height:         '26px',
          borderRadius:   '7px',
          background:     'var(--brand)',
          display:        'flex',
          alignItems:     'center',
          justifyContent: 'center',
          fontSize:       '13px',
          flexShrink:     0,
        }}>⚡</span>
        <span style={{
          fontFamily:    'var(--font-red-hat-display)',
          fontWeight:    700,
          fontSize:      '15px',
          color:         '#e4e4e7',
          letterSpacing: '-0.02em',
          flex:          1,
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
              fontSize:     '14px',
              borderRadius: 'var(--radius)',
              flexShrink:   0,
            }}
          >✕</button>
        )}
      </div>

      {/* New Chat */}
      <div style={{ padding: '0 12px 10px', flexShrink: 0 }}>
        <NewChatButton />
      </div>

      {/* Session List */}
      <div style={{
        flex:          1,
        overflowY:     'auto',
        padding:       '2px 8px',
        display:       'flex',
        flexDirection: 'column',
        gap:           '1px',
      }}>
        {sessions.length === 0 && (
          <p style={{
            color:      'var(--text-muted)',
            fontSize:   '13px',
            padding:    '24px 10px',
            textAlign:  'center',
            lineHeight: 1.7,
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

      {/* 底部工具栏 */}
      <div style={{
        borderTop:  '1px solid var(--layer-border)',
        overflowY:  'auto',
        flexShrink: 0,
        maxHeight:  '52vh',
      }}>
        <div style={{ padding: '14px 14px 10px' }}>
          <p style={{
            fontSize:      '10px',
            color:         'var(--text-muted)',
            marginBottom:  '8px',
            fontWeight:    600,
            letterSpacing: '0.07em',
            textTransform: 'uppercase',
          }}>数据文件</p>
          <FileUploadZone />
        </div>

        <Separator style={{ background: 'var(--layer-border)' }} />
        <SidebarChartSettings />

        <Separator style={{ background: 'var(--layer-border)' }} />
        <SidebarSessionTools />

        <Separator style={{ background: 'var(--layer-border)' }} />
        <SidebarSystemStatus />

        <Separator style={{ background: 'var(--layer-border)' }} />
        <div style={{ padding: '4px 6px 10px' }}>
          <ThemeToggle />
        </div>
      </div>

    </aside>
  )
}
