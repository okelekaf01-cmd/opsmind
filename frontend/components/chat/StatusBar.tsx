'use client'

import { useEffect, useRef, useState } from 'react'
import { getStatus }           from '@/lib/api'
import { useAppContext }        from '@/lib/context'
import type { SystemStatus }   from '@/types'

const POLL_INTERVAL = 8000

function fileLabel(status: SystemStatus | null, uploadedFile: { name: string } | null): string {
  if (uploadedFile) {
    const n = uploadedFile.name
    return n.length > 20 ? n.slice(0, 18) + '…' : n
  }
  if (status?.has_file && status.file_path) {
    const n = status.file_path.split(/[\\/]/).pop() ?? status.file_path
    return n.length > 20 ? n.slice(0, 18) + '…' : n
  }
  return '未加载'
}

interface DotProps { color: string }
function Dot({ color }: DotProps) {
  return (
    <span style={{
      display:      'inline-block',
      width:        '5px',
      height:       '5px',
      borderRadius: '50%',
      background:   color,
      flexShrink:   0,
    }} />
  )
}

const MODEL_LABELS: Record<string, string> = {
  fast: 'DeepSeek V4 Flash',
  deep: 'DeepSeek V4 Flash · 思考',
  pro:  'DeepSeek V4 Pro · 思考',
}

export function StatusBar({ modelPreset }: { modelPreset?: string }) {
  const { state } = useAppContext()
  const activeUploadedFile =
    state.activeSessionId ? state.uploadedFiles[state.activeSessionId] ?? null : null
  const [status, setStatus] = useState<SystemStatus | null>(null)
  const [error,  setError]  = useState(false)

  // pollRef 存储当前活跃的 poll 函数，供事件驱动即时刷新使用
  const pollRef = useRef<(() => void) | null>(null)

  useEffect(() => {
    let cancelled = false
    async function poll() {
      if (!state.activeSessionId) return
      try {
        const s = await getStatus(state.activeSessionId)
        if (!cancelled) { setStatus(s); setError(false) }
      } catch {
        if (!cancelled) setError(true)
      }
    }
    pollRef.current = poll
    poll()
    const id = setInterval(poll, POLL_INTERVAL)
    return () => { cancelled = true; clearInterval(id); pollRef.current = null }
  }, [state.activeSessionId])

  // F9: 挂载成功后立即刷新，不等下次轮询
  useEffect(() => {
    const handler = () => pollRef.current?.()
    window.addEventListener('dataspace-attached', handler)
    return () => window.removeEventListener('dataspace-attached', handler)
  }, [])

  const kbOk   = !error
  const fileOk = status?.has_file || !!activeUploadedFile

  return (
    <div style={{
      display:    'flex',
      alignItems: 'center',
      gap:        '20px',
      padding:    '10px 28px',
      borderBottom: '1px solid var(--layer-border)',
      flexShrink: 0,
    }}>
      <StatusItem dot="var(--text-subtle)" label="模型" value={MODEL_LABELS[modelPreset ?? 'fast'] ?? 'DeepSeek'} />
      <StatusItem
        dot={kbOk ? 'var(--success)' : 'var(--warning)'}
        label="知识库"
        value={kbOk ? '就绪' : '异常'}
      />
      <StatusItem
        dot={fileOk ? 'var(--success)' : 'var(--text-subtle)'}
        label="数据"
        value={fileLabel(status, activeUploadedFile)}
      />
    </div>
  )
}

function StatusItem({ dot, label, value }: { dot: string; label: string; value: string }) {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '7px' }}>
      <Dot color={dot} />
      <span style={{ fontSize: '11px', color: 'var(--text-muted)', letterSpacing: '0.01em' }}>{label}</span>
      <span style={{ fontSize: '11px', color: 'var(--text-muted)', opacity: 0.6 }}>{value}</span>
    </div>
  )
}
