'use client'

// P2 阶段由 B 填充完整的 ChatPanel
// P1 阶段：布局验证占位页

export default function ChatPage() {
  return (
    <div
      style={{
        flex: 1,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: 'var(--text-muted)',
        fontSize: '14px',
        gap: '8px',
      }}
    >
      <span style={{ fontSize: '24px' }}>💬</span>
      从左侧选择或新建对话
    </div>
  )
}
