'use client'

import { useState } from 'react'
import { motion, AnimatePresence } from 'framer-motion'
import { ChevronRight, RotateCcw, Check, FolderOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { updateChartsPath } from '@/lib/api'
import { cn } from '@/lib/utils'

const DEFAULT_PATH = './data/exports/charts'

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

export function SidebarChartSettings({ defaultOpen = false }: { defaultOpen?: boolean } = {}) {
  const [isOpen,    setIsOpen]    = useState(defaultOpen)
  const [draft,     setDraft]     = useState(DEFAULT_PATH)
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const [errMsg,    setErrMsg]    = useState<string | null>(null)

  const handleApply = async () => {
    if (saveState === 'saving') return
    setSaveState('saving')
    setErrMsg(null)
    try {
      await updateChartsPath(draft.trim())
      setSaveState('saved')
      setTimeout(() => setSaveState('idle'), 2000)
    } catch (e) {
      setErrMsg(e instanceof Error ? e.message : '设置失败')
      setSaveState('error')
      setTimeout(() => setSaveState('idle'), 3000)
    }
  }

  const handleReset = () => {
    setDraft(DEFAULT_PATH)
    setErrMsg(null)
    setSaveState('idle')
  }

  return (
    <section className="px-3 py-2">
      <button
        onClick={() => setIsOpen(p => !p)}
        className="flex w-full items-center gap-2 text-left text-[11px] font-semibold uppercase tracking-widest text-[var(--text-muted)] transition-colors hover:text-[var(--text)] focus-visible:outline-none"
      >
        <FolderOpen className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">图表设置</span>
        <ChevronRight
          className={cn(
            'h-3 w-3 shrink-0 transition-transform duration-200',
            isOpen && 'rotate-90',
          )}
        />
      </button>

      <AnimatePresence initial={false}>
        {isOpen && (
          <motion.div
            key="chart-settings"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeInOut' }}
            className="overflow-hidden"
          >
            <div className="mt-2 space-y-2">
              <Input
                value={draft}
                onChange={e => { setDraft(e.target.value); setSaveState('idle') }}
                placeholder="./data/exports/charts"
                className="h-8 border-[var(--border)] bg-[var(--surface)] text-[13px] text-[var(--text)] placeholder:text-[var(--text-muted)] focus-visible:ring-[var(--brand)]"
              />

              {errMsg && (
                <p className="text-[11px] text-[var(--error)]">{errMsg}</p>
              )}

              <div className="flex gap-1.5">
                <TooltipProvider delayDuration={400}>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={handleReset}
                        className="h-7 gap-1 px-2 text-[11px] text-[var(--text-muted)] hover:bg-[var(--surface-high)] hover:text-[var(--text)]"
                      >
                        <RotateCcw className="h-3 w-3" />
                        重置
                      </Button>
                    </TooltipTrigger>
                    <TooltipContent side="bottom" className="text-xs">
                      恢复默认路径
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>

                <Button
                  size="sm"
                  onClick={handleApply}
                  disabled={saveState === 'saving' || draft.trim() === ''}
                  className={cn(
                    'h-7 flex-1 gap-1 text-[11px] transition-all',
                    saveState === 'saved'
                      ? 'bg-[var(--success)] text-white hover:bg-[var(--success)]'
                      : 'bg-[var(--brand)] text-white hover:bg-[var(--brand-hover)]',
                  )}
                >
                  {saveState === 'saving' ? (
                    '保存中...'
                  ) : saveState === 'saved' ? (
                    <><Check className="h-3 w-3" />已保存</>
                  ) : (
                    '应用'
                  )}
                </Button>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  )
}
