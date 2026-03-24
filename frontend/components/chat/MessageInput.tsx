'use client'

import { useRef, useState } from 'react'

interface MessageInputProps {
  isStreaming: boolean
  disabled:    boolean
  disabledReason?: string
  onSend:      (query: string) => void
  onStop:      () => void
}

export function MessageInput({
  isStreaming,
  disabled,
  disabledReason,
  onSend,
  onStop,
}: MessageInputProps) {
  const [value, setValue] = useState('')
  const textareaRef       = useRef<HTMLTextAreaElement>(null)

  const canSend = value.trim().length > 0 && !isStreaming && !disabled

  const handleSend = () => {
    if (!canSend) return
    const q = value.trim()
    setValue('')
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

  const placeholder = disabled
    ? (disabledReason ?? '请先选择或新建一个对话')
    : isStreaming
    ? '正在思考中...'
    : '向 OpsMind 提问…'

  return (
    <div style={{
      padding:    '12px 24px 22px',
      background: 'var(--bg)',
      flexShrink: 0,
    }}>
      <div style={{ maxWidth: 'var(--chat-width)', margin: '0 auto' }}>
        <div style={{
          display:      'flex',
          gap:          '10px',
          alignItems:   'flex-end',
          background:   'var(--surface)',
          border:       '1px solid var(--input-border)',
          borderRadius: 'var(--radius-xl)',
          padding:      '12px 14px 12px 20px',
          boxShadow:    'var(--shadow-input)',
          transition:   'border-color 0.15s',
        }}>
          <textarea
            ref={textareaRef}
            value={value}
            onChange={handleChange}
            onKeyDown={handleKeyDown}
            placeholder={placeholder}
            disabled={disabled || isStreaming}
            rows={1}
            style={{
              flex:       1,
              background: 'none',
              border:     'none',
              outline:    'none',
              color:      'var(--text-bright)',
              fontSize:   '16px',
              lineHeight: '1.6',
              resize:     'none',
              minHeight:  '22px',
              maxHeight:  '160px',
              overflow:   'auto',
              fontFamily: 'var(--font-inter)',
            }}
          />

          {isStreaming ? (
            <button
              onClick={onStop}
              title="停止生成"
              style={{
                flexShrink:     0,
                width:          '30px',
                height:         '30px',
                borderRadius:   '50%',
                background:     'rgba(248,113,113,0.12)',
                border:         '1px solid rgba(248,113,113,0.3)',
                color:          'var(--error)',
                cursor:         'pointer',
                fontSize:       '10px',
                display:        'flex',
                alignItems:     'center',
                justifyContent: 'center',
              }}
            >■</button>
          ) : (
            <button
              onClick={handleSend}
              disabled={!canSend}
              title="发送（Enter）"
              style={{
                flexShrink:     0,
                width:          '30px',
                height:         '30px',
                borderRadius:   '50%',
                background:     canSend ? 'var(--text)' : 'rgba(255,255,255,0.07)',
                border:         'none',
                color:          canSend ? 'var(--bg)' : 'var(--text-subtle)',
                cursor:         canSend ? 'pointer' : 'default',
                fontSize:       '15px',
                display:        'flex',
                alignItems:     'center',
                justifyContent: 'center',
                transition:     'background 0.15s, color 0.15s',
              }}
            >↑</button>
          )}
        </div>
      </div>
    </div>
  )
}
