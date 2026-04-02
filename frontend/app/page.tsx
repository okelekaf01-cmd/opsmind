'use client'

import { useEffect } from 'react'
import { useRouter } from 'next/navigation'
import { getWorkbenchSettings } from '@/lib/api'
import { isAuthenticated } from '@/lib/auth'

export default function Home() {
  const router = useRouter()

  useEffect(() => {
    if (!isAuthenticated()) {
      router.replace('/landing')
      return
    }

    let cancelled = false
    getWorkbenchSettings()
      .then(settings => {
        if (!cancelled) {
          window.localStorage.setItem('opsmind-theme', settings.theme)
          window.localStorage.setItem('opsmind-default-report-format', settings.default_report_format)
          document.documentElement.classList.toggle('light', settings.theme === 'light')
          router.replace('/landing')
        }
      })
      .catch(() => {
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
