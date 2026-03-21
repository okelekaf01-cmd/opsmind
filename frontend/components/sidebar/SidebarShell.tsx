'use client'

// P1 阶段：侧边栏布局壳
// P2 阶段由 B 替换为完整 Sidebar（含 SessionItem、FileUploadZone）

export function SidebarShell() {
  return (
    <aside
      style={{
        width: '260px',
        flexShrink: 0,
        height: '100%',
        background: 'var(--surface)',
        borderRight: '1px solid var(--border)',
        display: 'flex',
        flexDirection: 'column',
        overflow: 'hidden',
      }}
    >
      {/* Logo / Brand */}
      <div
        style={{
          padding: '20px 16px 16px',
          borderBottom: '1px solid var(--border)',
          display: 'flex',
          alignItems: 'center',
          gap: '10px',
        }}
      >
        <span
          style={{
            width: '28px',
            height: '28px',
            borderRadius: '8px',
            background: 'var(--brand)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '14px',
            flexShrink: 0,
          }}
        >
          ⚡
        </span>
        <span
          style={{
            fontFamily: 'var(--font-red-hat-display)',
            fontWeight: 700,
            fontSize: '16px',
            color: 'var(--text)',
            letterSpacing: '-0.02em',
          }}
        >
          OpsMind
        </span>
      </div>

      {/* 占位内容 — P2 替换 */}
      <div
        style={{
          flex: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: 'var(--text-muted)',
          fontSize: '12px',
        }}
      >
        会话列表 (P2)
      </div>
    </aside>
  )
}
