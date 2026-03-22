'use client'

import { useEffect, useState } from 'react'
import { Separator }           from '@/components/ui/separator'
import { StatusCard }          from '@/components/ui/StatusCard'
import type { StatusCardVariant } from '@/components/ui/StatusCard'
import { getStatus }           from '@/lib/api'
import { useAppContext }        from '@/lib/context'
import type { SystemStatus }   from '@/types'

const POLL_INTERVAL = 8000   // ms — 后台轮询，不需要太频繁

function fileVariant(status: SystemStatus | null): StatusCardVariant {
  if (!status) return 'neutral'
  return status.has_file ? 'ok' : 'warn'
}

function fileValue(status: SystemStatus | null, uploadedFile: { name: string } | null): string {
  if (uploadedFile) return uploadedFile.name.slice(0, 18) + (uploadedFile.name.length > 18 ? '…' : '')
  if (status?.has_file && status.file_path) {
    const name = status.file_path.split(/[\\/]/).pop() ?? status.file_path
    return name.slice(0, 18) + (name.length > 18 ? '…' : '')
  }
  return '未加载'
}

export function StatusBar() {
  const { state } = useAppContext()
  const [status, setStatus]   = useState<SystemStatus | null>(null)
  const [error,  setError]    = useState(false)

  useEffect(() => {
    let cancelled = false

    async function poll() {
      if (!state.activeSessionId) return
      try {
        const s = await getStatus()
        if (!cancelled) { setStatus(s); setError(false) }
      } catch {
        if (!cancelled) setError(true)
      }
    }

    poll()
    const id = setInterval(poll, POLL_INTERVAL)
    return () => { cancelled = true; clearInterval(id) }
  }, [state.activeSessionId])

  // 知识库状态目前后端不单独暴露，固定为就绪（ChromaDB 常驻）
  const kbVariant: StatusCardVariant = error ? 'warn' : 'ok'
  const kbValue                      = error ? '连接异常' : '就绪'

  return (
    <div className="shrink-0 px-4 pt-3 pb-0">
      <div className="flex items-stretch gap-2">
        <StatusCard
          label="当前模型"
          value="DeepSeek"
          variant="neutral"
          tooltip="通过 OpenAI 兼容接口调用 DeepSeek 系列模型"
        />

        <StatusCard
          label="知识库状态"
          value={kbValue}
          variant={kbVariant}
          tooltip="ChromaDB 向量知识库 — 常驻内存"
        />

        <StatusCard
          label="数据文件"
          value={fileValue(status, state.uploadedFile)}
          variant={fileVariant(status)}
          tooltip={
            status?.has_file
              ? `消息数：${status.message_count}　意图：${status.intent ?? '—'}`
              : '请在左侧上传 Excel / CSV 文件'
          }
        />
      </div>

      <Separator className="mt-3 bg-[var(--border)]" />
    </div>
  )
}
