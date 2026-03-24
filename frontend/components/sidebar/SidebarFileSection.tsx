'use client'

import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { FileText, Trash2, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { DataPreviewTable } from '@/components/ui/DataPreviewTable'
import { FileUploadZone } from '@/components/sidebar/FileUploadZone'
import { clearFile } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import { cn } from '@/lib/utils'

export function SidebarFileSection() {
  const { state, dispatch } = useAppContext()
  const { uploadedFile, activeSessionId } = state

  const hasFile = !!uploadedFile && uploadedFile.sessionId === activeSessionId

  const [isPreviewOpen, setIsPreviewOpen] = useState(false)
  const [isClearing,    setIsClearing]    = useState(false)

  const handleClear = async () => {
    if (!activeSessionId || isClearing) return
    setIsClearing(true)
    try {
      await clearFile(activeSessionId)
    } catch {
      // 网络失败也清除本地状态
    } finally {
      dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId })
      setIsClearing(false)
      setIsPreviewOpen(false)
    }
  }

  return (
    <section className="space-y-2 px-3 py-2">
      <p className="text-[10px] font-semibold uppercase tracking-widest text-[var(--text-muted)]">
        数据文件
      </p>

      {!hasFile ? (
        <FileUploadZone />
      ) : (
        <div className="overflow-hidden rounded-lg border border-[var(--border)] bg-[var(--surface-high)]">
          {/* 文件元信息行 */}
          <div className="flex items-center gap-2 px-3 py-2.5">
            <FileText className="h-4 w-4 shrink-0 text-[var(--brand)]" />
            <div className="min-w-0 flex-1">
              <p className="truncate text-[13px] font-medium text-[var(--text)]">
                {uploadedFile.name}
              </p>
              <p className="text-[11px] text-[var(--text-muted)]">
                {uploadedFile.rows.toLocaleString()} 行 × {uploadedFile.columns} 列
              </p>
            </div>

            <TooltipProvider delayDuration={400}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    disabled={isClearing}
                    onClick={handleClear}
                    className="h-7 w-7 shrink-0 text-[var(--text-muted)] hover:bg-[rgba(248,113,113,0.1)] hover:text-[var(--error)]"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </TooltipTrigger>
                <TooltipContent side="right" className="text-xs">
                  清除文件
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          </div>

          {/* 数据预览折叠区 */}
          {uploadedFile.preview && uploadedFile.preview.length > 0 && (
            <>
              <div className="h-px bg-[var(--border)]" />
              <button
                onClick={() => setIsPreviewOpen(p => !p)}
                className="flex w-full items-center gap-1.5 px-3 py-2 text-left text-[12px] text-[var(--text-muted)] transition-colors hover:text-[var(--text)] focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-[var(--ring)]"
              >
                <ChevronRight
                  className={cn(
                    'h-3 w-3 shrink-0 transition-transform duration-200',
                    isPreviewOpen && 'rotate-90',
                  )}
                />
                数据预览
              </button>

              <AnimatePresence initial={false}>
                {isPreviewOpen && (
                  <motion.div
                    key="preview"
                    initial={{ height: 0, opacity: 0 }}
                    animate={{ height: 'auto', opacity: 1 }}
                    exit={{ height: 0, opacity: 0 }}
                    transition={{ duration: 0.2, ease: 'easeInOut' }}
                    className="overflow-hidden"
                  >
                    <div className="px-3 pb-3">
                      <DataPreviewTable data={uploadedFile.preview} />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </>
          )}
        </div>
      )}
    </section>
  )
}
