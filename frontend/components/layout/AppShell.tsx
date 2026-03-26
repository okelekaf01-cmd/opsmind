'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { AnimatePresence, motion } from 'framer-motion'
import { Sidebar } from '@/components/sidebar/Sidebar'
import { getCurrentUser } from '@/lib/api'
import { clearToken, isAuthenticated } from '@/lib/auth'
import { useBreakpoint } from '@/lib/useBreakpoint'

export function AppShell({ children }: { children: React.ReactNode }) {
  const bp = useBreakpoint()
  const router = useRouter()
  const [isOpen, setIsOpen] = useState(true)
  const [authReady, setAuthReady] = useState(false)

  useEffect(() => {
    if (!isAuthenticated()) {
      router.replace('/login')
      return
    }
    let cancelled = false
    getCurrentUser()
      .then(() => {
        if (!cancelled) setAuthReady(true)
      })
      .catch(() => {
        clearToken()
        if (!cancelled) router.replace('/login')
      })
    return () => {
      cancelled = true
    }
  }, [router])

  useEffect(() => {
    if (bp === null) return
    setIsOpen(bp === 'xl' || bp === 'lg')
  }, [bp])

  if (!authReady) {
    return (
      <div
        style={{
          display: 'grid',
          placeItems: 'center',
          height: '100%',
          background: 'var(--bg)',
          color: 'var(--text-muted)',
          fontSize: '14px',
        }}
      >
        正在验证登录状态...
      </div>
    )
  }

  if (bp === 'sm') {
    return (
      <div style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        height: '100%',
        flexDirection: 'column',
        gap: '12px',
        padding: '24px',
        textAlign: 'center',
        background: 'var(--bg)',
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

  const isDrawer = bp === 'md'
  const canToggle = bp === 'md' || bp === 'lg'

  return (
    <div style={{ display: 'flex', height: '100%', overflow: 'hidden', position: 'relative' }}>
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
              position: 'fixed',
              inset: 0,
              zIndex: 30,
              background: 'rgba(0,0,0,0.5)',
            }}
          />
        )}
      </AnimatePresence>

      {isDrawer ? (
        <motion.div
          animate={{ x: isOpen ? 0 : -288 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            width: '288px',
            height: '100%',
            zIndex: 40,
          }}
        >
          <Sidebar onClose={() => setIsOpen(false)} />
        </motion.div>
      ) : (
        <motion.div
          animate={{ width: isOpen ? 288 : 0 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{ flexShrink: 0, overflow: 'hidden', height: '100%' }}
        >
          <div style={{ width: '288px', height: '100%' }}>
            <Sidebar onClose={canToggle ? () => setIsOpen(false) : undefined} />
          </div>
        </motion.div>
      )}

      <main style={{
        flex: 1,
        minWidth: 0,
        display: 'flex',
        flexDirection: 'column',
        background: 'var(--bg)',
        overflow: 'hidden',
        position: 'relative',
      }}>
        {canToggle && !isOpen && (
          <button
            onClick={() => setIsOpen(true)}
            title="展开侧边栏"
            style={{
              position: 'absolute',
              top: '12px',
              left: '12px',
              zIndex: 20,
              background: 'var(--surface)',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              color: 'var(--text-muted)',
              cursor: 'pointer',
              padding: '6px 10px',
              fontSize: '16px',
              lineHeight: 1,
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
