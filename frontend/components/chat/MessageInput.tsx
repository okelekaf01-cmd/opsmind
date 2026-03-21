'use client'

import { useRef, useState } from 'react'

interface MessageInputProps {
  isStreaming: boolean
  disabled:    boolean
  onSend:      (query: string) => void
  onStop:      () => void
}

export function MessageInput({ isStreaming, disabled, onSend, onStop }: MessageInputProps) {
  const [value, setValue]   = useState('')
  const textareaRef         = useRef<HTMLTextAreaElement>(null)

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
    ? '请先选择或新建一个对话'
    : isStreaming
    ? '正在处理中...'
    : '输入问题，回车发送（Shift+Enter 换行）'

  return (
    <div style={{
      padding:    '10px 16px 14px',
      borderTop:  '1px solid var(--border)',
      background: 'var(--bg)',
      flexShrink:  0,
    }}>
      <div style={{
        display:      'flex',
        gap:          '10px',
        alignItems:   'flex-end',
        background:   'var(--surface)',
        border:       '1px solid var(--border)',
        borderRadius: 'var(--radius-lg)',
        padding:      '10px 12px',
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
            flex:        1,
            background:  'none',
            border:      'none',
            outline:     'none',
            color:       'var(--text)',
            fontSize:    '14px',
            lineHeight:  '1.5',
            resize:      'none',
            minHeight:   '22px',
            maxHeight:   '160px',
            overflow:    'auto',
            fontFamily:  'var(--font-inter)',
          }}
        />

        {isStreaming ? (
          <button
            onClick={onStop}
            title="停止生成"
            style={{
              flexShrink:     0,
              width:          '32px',
              height:         '32px',
              borderRadius:   'var(--radius)',
              background:     'rgba(248,113,113,0.15)',
              border:         '1px solid var(--error)',
              color:          'var(--error)',
              cursor:         'pointer',
              fontSize:       '13px',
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
              width:          '32px',
              height:         '32px',
              borderRadius:   'var(--radius)',
              background:     canSend ? 'var(--brand)' : 'var(--surface-high)',
              border:         'none',
              color:          canSend ? '#fff' : 'var(--text-muted)',
              cursor:         canSend ? 'pointer' : 'default',
              fontSize:       '18px',
              display:        'flex',
              alignItems:     'center',
              justifyContent: 'center',
              transition:     'background 0.15s',
            }}
          >↑</button>
        )}
      </div>
    </div>
  )
}
