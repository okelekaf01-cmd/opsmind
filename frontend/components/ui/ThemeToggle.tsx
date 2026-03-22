'use client'

import { useTheme } from '@/lib/useTheme'

export function ThemeToggle() {
  const { theme, toggle } = useTheme()
  const isLight = theme === 'light'

  return (
    <button
      onClick={toggle}
      title={isLight ? '切换暗色模式' : '切换浅色模式'}
      style={{
        display:        'flex',
        alignItems:     'center',
        gap:            '8px',
        width:          '100%',
        padding:        '9px 14px',
        background:     'none',
        border:         'none',
        borderRadius:   '10px',
        cursor:         'pointer',
        color:          'var(--text)',
        fontSize:       '13px',
        textAlign:      'left',
        transition:     'background 0.12s, color 0.12s',
      }}
      onMouseEnter={e => {
        (e.currentTarget as HTMLButtonElement).style.background = 'var(--session-hover-bg)'
        ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--text-bright)'
      }}
      onMouseLeave={e => {
        (e.currentTarget as HTMLButtonElement).style.background = 'none'
        ;(e.currentTarget as HTMLButtonElement).style.color = 'var(--text-muted)'
      }}
    >
      <span style={{ fontSize: '15px', lineHeight: 1 }}>
        {isLight ? '🌙' : '☀'}
      </span>
      {isLight ? '暗色模式' : '浅色模式'}
    </button>
  )
}
