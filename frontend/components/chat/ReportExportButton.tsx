'use client'

import { useEffect, useState, type CSSProperties } from 'react'
import { Download } from 'lucide-react'
import { exportReport } from '@/lib/api'
import { useAppContext, useMessages } from '@/lib/context'

export function ReportExportButton() {
  const { state } = useAppContext()
  const sessionId = state.activeSessionId
  const messages = useMessages(sessionId ?? '')
  const [open, setOpen] = useState(false)
  const [loadingFormat, setLoadingFormat] = useState<'md' | 'pdf' | null>(null)
  const [defaultFormat, setDefaultFormat] = useState<'md' | 'pdf'>('md')

  const canExport = !!sessionId && messages.some(message => message.role === 'assistant' && message.content.trim())

  useEffect(() => {
    const stored = typeof window !== 'undefined'
      ? window.localStorage.getItem('opsmind-default-report-format')
      : null
    if (stored === 'pdf' || stored === 'md') {
      setDefaultFormat(stored)
    }
  }, [])

  const handleExport = async (format: 'md' | 'pdf') => {
    if (!sessionId) return
    setLoadingFormat(format)
    try {
      const blob = await exportReport(sessionId, format)
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `opsmind-report-${sessionId}.${format}`
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      URL.revokeObjectURL(url)
    } finally {
      setLoadingFormat(null)
      setOpen(false)
    }
  }

  return (
    <div style={{ position: 'relative' }}>
      <button
        onClick={() => setOpen(value => !value)}
        disabled={!canExport || !!loadingFormat}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '8px',
          borderRadius: '999px',
          border: '1px solid var(--input-border)',
          background: 'color-mix(in srgb, var(--surface) 80%, transparent)',
          color: canExport ? 'var(--text-bright)' : 'var(--text-muted)',
          padding: '10px 14px',
          fontSize: '13px',
          fontWeight: 600,
          cursor: canExport ? 'pointer' : 'not-allowed',
        }}
      >
        <Download size={14} />
        <span>{loadingFormat ? `导出 ${loadingFormat.toUpperCase()}...` : '导出报告'}</span>
      </button>

      {open && canExport && !loadingFormat && (
        <div
          style={{
            position: 'absolute',
            top: 'calc(100% + 8px)',
            right: 0,
            minWidth: '180px',
            borderRadius: '18px',
            border: '1px solid var(--layer-border)',
            background: 'var(--surface)',
            boxShadow: '0 20px 40px rgba(0,0,0,0.16)',
            padding: '8px',
            display: 'grid',
            gap: '6px',
            zIndex: 30,
          }}
        >
          <button onClick={() => void handleExport('md')} style={menuButtonStyle}>
            导出 Markdown {defaultFormat === 'md' ? '· 默认' : ''}
          </button>
          <button onClick={() => void handleExport('pdf')} style={menuButtonStyle}>
            导出 PDF {defaultFormat === 'pdf' ? '· 默认' : ''}
          </button>
        </div>
      )}
    </div>
  )
}

const menuButtonStyle: CSSProperties = {
  border: 'none',
  background: 'transparent',
  color: 'var(--text)',
  padding: '10px 12px',
  textAlign: 'left',
  borderRadius: '12px',
  cursor: 'pointer',
}
