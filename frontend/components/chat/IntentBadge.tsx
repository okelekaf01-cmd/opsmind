interface IntentBadgeProps {
  primary: string
  logic?: string
  domain?: string
}

// 颜色固定映射，不依赖外部主题
const PRIMARY_COLOR: Record<string, string> = {
  DATA: '#8B53FF',
  RAG:  '#34D399',
}

export function IntentBadge({ primary, logic, domain }: IntentBadgeProps) {
  const color = PRIMARY_COLOR[primary] ?? 'var(--text-muted)'
  const labels = [primary, logic, domain].filter(Boolean) as string[]

  return (
    <div style={{ display: 'flex', gap: '5px', flexWrap: 'wrap' }}>
      {labels.map((label, i) => (
        <span
          key={label}
          style={{
            display: 'inline-block',
            padding: '2px 8px',
            borderRadius: '999px',
            fontSize: '11px',
            fontWeight: 500,
            letterSpacing: '0.04em',
            background: i === 0 ? `${color}20` : 'rgba(255,255,255,0.05)',
            color:      i === 0 ? color         : 'var(--text-muted)',
            border: `1px solid ${i === 0 ? `${color}40` : 'var(--border)'}`,
          }}
        >
          {label}
        </span>
      ))}
    </div>
  )
}
