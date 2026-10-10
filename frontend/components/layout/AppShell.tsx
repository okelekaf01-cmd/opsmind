'use client'

import { useEffect, useMemo, useState } from 'react'
import { usePathname, useRouter } from 'next/navigation'
import { AnimatePresence, motion } from 'framer-motion'
import { Sidebar } from '@/components/sidebar/Sidebar'
import { getCurrentUser } from '@/lib/api'
import { buildLoginRedirectPath, clearToken, isAuthenticated } from '@/lib/auth'
import { isFeishuEnv } from '@/lib/feishu'
import { useBreakpoint } from '@/lib/useBreakpoint'

const SIDEBAR_WIDTH = 304

export function AppShell({ children }: { children: React.ReactNode }) {
  const bp = useBreakpoint()
  const router = useRouter()
  const pathname = usePathname()
  const inFeishu = useMemo(() => isFeishuEnv(), [])
  const [isOpen, setIsOpen] = useState(true)
  const [authReady, setAuthReady] = useState(false)

  useEffect(() => {
    setAuthReady(false)
    if (!isAuthenticated()) {
      router.replace(buildLoginRedirectPath(pathname))
      return
    }

    let cancelled = false
    getCurrentUser()
      .then(() => {
        if (!cancelled) setAuthReady(true)
      })
      .catch(() => {
        clearToken()
        if (!cancelled) router.replace(buildLoginRedirectPath(pathname))
      })

    return () => {
      cancelled = true
    }
  }, [pathname, router])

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
        Validating session...
      </div>
    )
  }

  const isDrawer = bp === 'sm' || bp === 'md'
  const canToggle = bp === 'sm' || bp === 'md' || bp === 'lg'

  if (inFeishu) {
    return (
      <main
        style={{
          flex: 1,
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          height: '100%',
          background: 'var(--bg)',
          overflow: 'hidden',
        }}
      >
        {children}
      </main>
    )
  }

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
          animate={{ x: isOpen ? 0 : -SIDEBAR_WIDTH }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{
            position: 'fixed',
            top: 0,
            left: 0,
            width: `${SIDEBAR_WIDTH}px`,
            height: '100%',
            zIndex: 40,
          }}
        >
          <Sidebar onClose={() => setIsOpen(false)} />
        </motion.div>
      ) : (
        <motion.div
          animate={{ width: isOpen ? SIDEBAR_WIDTH : 0 }}
          transition={{ type: 'spring', stiffness: 320, damping: 32 }}
          style={{ flexShrink: 0, overflow: 'hidden', height: '100%' }}
        >
          <div style={{ width: `${SIDEBAR_WIDTH}px`, height: '100%' }}>
            <Sidebar onClose={canToggle ? () => setIsOpen(false) : undefined} />
          </div>
        </motion.div>
      )}

      <main
        style={{
          flex: 1,
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          background: 'var(--bg)',
          overflow: 'hidden',
          position: 'relative',
        }}
      >
        {canToggle && !isOpen && (
          <button
            onClick={() => setIsOpen(true)}
            title="Expand sidebar"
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
            +
          </button>
        )}
        {children}
      </main>
    </div>
  )
}
