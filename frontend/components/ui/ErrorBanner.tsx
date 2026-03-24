'use client'

interface ErrorBannerProps {
  onRetry: () => void
  message?: string
}

export function ErrorBanner({ onRetry, message }: ErrorBannerProps) {
  return (
    <div
      role="alert"
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '10px',
        padding: '10px 14px',
        borderRadius: 'var(--radius)',
        background: 'rgba(251, 191, 36, 0.1)',
        border: '1px solid var(--warning)',
        color: 'var(--warning)',
        fontSize: '14px',
        lineHeight: 1.5,
      }}
    >
      <span style={{ flexShrink: 0 }}>⚠</span>
      <span style={{ flex: 1 }}>{message || '连接中断，内容可能不完整'}</span>
      <button
        onClick={onRetry}
        style={{
          flexShrink: 0,
          background: 'rgba(251, 191, 36, 0.12)',
          border: '1px solid var(--warning)',
          borderRadius: 'var(--radius)',
          color: 'var(--warning)',
          cursor: 'pointer',
          padding: '4px 12px',
          fontSize: '13px',
          fontWeight: 500,
          whiteSpace: 'nowrap',
        }}
      >
        重新发送
      </button>
    </div>
  )
}
