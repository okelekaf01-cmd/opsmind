'use client'

import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Sidebar }         from '@/components/sidebar/Sidebar'
import { useBreakpoint }   from '@/lib/useBreakpoint'

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  const bp = useBreakpoint()
  const [isOpen, setIsOpen] = useState(true) // SSR 默认展开，客户端按断点修正

  // 断点首次解析后设置初始状态
  useEffect(() => {
    if (bp === null) return
    setIsOpen(bp === 'xl' || bp === 'lg')
  }, [bp])

  // ── <768px：桌面提示 ─────────────────────────────────────────
  if (bp === 'sm') {
    return (
      <div style={{
        display:        'flex',
        alignItems:     'center',
        justifyContent: 'center',
        height:         '100%',
        flexDirection:  'column',
        gap:            '12px',
        padding:        '24px',
        textAlign:      'center',
        background:     'var(--bg)',
      }}>
        <span style={{ fontSize: '42px' }}>🖥</span>
        <p style={{ fontSize: '15px', color: 'var(--text)', fontWeight: 600, margin: 0 }}>
          建议在桌面端使用
        </p>
        <p style={{ fontSize: '13px', color: 'var(--text-muted)', maxWidth: '280px', lineHeight: 1.6, margin: 0 }}>
          OpsMind 在 1024px 以上分辨率下体验最佳
        </p>
      </div>
    )
  }

  const isDrawer  = bp === 'md'   // 768–1023：抽屉覆盖模式
  const canToggle = bp === 'md' || bp === 'lg' // xl：sidebar 始终可见

  return (
    <div style={{ display: 'flex', height: '100%', overflow: 'hidden', position: 'relative' }}>

      {/* 抽屉背板 — md 断点专用 */}
      <AnimatePresence>
        {isDrawer && isOpen && (
          <motion.div
            key="backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
            onClick={() => setIsOpen(false)}
            style={{
              position:   'fixed',
              inset:      0,
              zIndex:     30,
              background: 'rgba(0,0,0,0.5)',
            }}
          />
        )}
      </AnimatePresence>

      {/* Sidebar */}
      {isDrawer ? (
        // md：固定抽屉，不占文档流
        <motion.div
          animate={{ x: isOpen ? 0 : -260 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{
            position: 'fixed', top: 0, left: 0,
            width: '260px', height: '100%', zIndex: 40,
          }}
        >
          <Sidebar onClose={() => setIsOpen(false)} />
        </motion.div>
      ) : (
        // xl/lg：推入模式，动画宽度撑开布局
        <motion.div
          animate={{ width: isOpen ? 260 : 0 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{ flexShrink: 0, overflow: 'hidden', height: '100%' }}
        >
          <div style={{ width: '260px', height: '100%' }}>
            <Sidebar onClose={canToggle ? () => setIsOpen(false) : undefined} />
          </div>
        </motion.div>
      )}

      {/* 主区域 */}
      <main style={{
        flex:          1,
        minWidth:      0,
        display:       'flex',
        flexDirection: 'column',
        background:    'var(--bg)',
        overflow:      'hidden',
        position:      'relative',
      }}>
        {/* 汉堡菜单 — sidebar 折叠后显示 */}
        {canToggle && !isOpen && (
          <button
            onClick={() => setIsOpen(true)}
            title="展开侧边栏"
            style={{
              position:     'absolute',
              top:          '12px',
              left:         '12px',
              zIndex:       20,
              background:   'var(--surface)',
              border:       '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              color:        'var(--text-muted)',
              cursor:       'pointer',
              padding:      '6px 10px',
              fontSize:     '16px',
              lineHeight:   1,
            }}
          >
            ☰
          </button>
        )}

        {children}
      </main>
    </div>
  )
}
