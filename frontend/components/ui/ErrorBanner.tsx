'use client'

interface ErrorBannerProps {
  message: string
  onDismiss?: () => void
}

export function ErrorBanner({ message, onDismiss }: ErrorBannerProps) {
  return (
    <div
      role="alert"
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: '8px',
        padding: '10px 14px',
        borderRadius: 'var(--radius)',
        background: 'rgba(248, 113, 113, 0.1)',
        border: '1px solid var(--error)',
        color: 'var(--error)',
        fontSize: '14px',
        lineHeight: 1.5,
      }}
    >
      <span style={{ flexShrink: 0 }}>⚠</span>
      <span style={{ flex: 1 }}>{message}</span>
      {onDismiss && (
        <button
          onClick={onDismiss}
          aria-label="关闭错误提示"
          style={{
            flexShrink: 0,
            background: 'none',
            border: 'none',
            color: 'var(--error)',
            cursor: 'pointer',
            padding: '2px 6px',
            fontSize: '14px',
            lineHeight: 1,
            borderRadius: 'var(--radius)',
            opacity: 0.8,
          }}
        >
          ✕
        </button>
      )}
    </div>
  )
}
