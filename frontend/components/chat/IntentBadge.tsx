interface IntentBadgeProps {
  primary: string
  logic?: string
  domain?: string
}

// 低饱和度圆点颜色（仅视觉提示，不喧宾夺主）
const DOT_COLOR: Record<string, string> = {
  CHAT: '#7a5a2e',   // 温暖棕金
  DATA: '#7c6fa0',   // 低饱和紫
  RAG:  '#3d7a65',   // 低饱和绿
}

export function IntentBadge({ primary, logic, domain }: IntentBadgeProps) {
  const dotColor = DOT_COLOR[primary] ?? '#52525b'
  const labels = [primary, logic, domain].filter(Boolean) as string[]

  return (
    <div style={{ display: 'flex', gap: '5px', flexWrap: 'wrap', alignItems: 'center' }}>
      {labels.map((label, i) => (
        <span
          key={label}
          style={{
            display:       'inline-flex',
            alignItems:    'center',
            gap:           '5px',
            padding:       '2px 8px',
            borderRadius:  '6px',
            fontSize:      '11px',
            fontWeight:    500,
            letterSpacing: '0.02em',
            background:    'var(--badge-bg)',
            color:         'var(--text-muted)',
          }}
        >
          {i === 0 && (
            <span style={{
              width:        '4px',
              height:       '4px',
              borderRadius: '50%',
              background:   dotColor,
              display:      'inline-block',
              flexShrink:   0,
            }} />
          )}
          {label}
        </span>
      ))}
    </div>
  )
}
