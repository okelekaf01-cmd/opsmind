'use client'

import { Sidebar } from '@/components/sidebar/Sidebar'

export default function ChatLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div style={{ display: 'flex', height: '100%', overflow: 'hidden' }}>
      {/* 左侧栏：固定宽度 260px */}
      <Sidebar />

      {/* 主区域：自适应 */}
      <main
        style={{
          flex: 1,
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          background: 'var(--bg)',
          overflow: 'hidden',
        }}
      >
        {children}
      </main>
    </div>
  )
}
