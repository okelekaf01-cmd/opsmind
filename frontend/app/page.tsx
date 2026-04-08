'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { getCurrentUser, getWorkbenchSettings } from '@/lib/api'
import { clearToken, getWorkbenchHomePath, isAuthenticated } from '@/lib/auth'

export default function Home() {
  const router = useRouter()

  useEffect(() => {
    if (!isAuthenticated()) {
      router.replace('/landing')
      return
    }

    let cancelled = false
    Promise.all([getCurrentUser(), getWorkbenchSettings()])
      .then(([, settings]) => {
        if (cancelled) return
        window.localStorage.setItem('opsmind-theme', settings.theme)
        window.localStorage.setItem('opsmind-default-report-format', settings.default_report_format)
        document.documentElement.classList.toggle('light', settings.theme === 'light')
        router.replace(getWorkbenchHomePath(settings.default_home))
      })
      .catch(() => {
        clearToken()
        if (!cancelled) {
          router.replace('/landing')
        }
      })

    return () => {
      cancelled = true
    }
  }, [router])

  return null
}
