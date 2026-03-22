'use client'

import { Card, CardContent } from '@/components/ui/card'
import { Badge }             from '@/components/ui/badge'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'

export type StatusCardVariant = 'ok' | 'warn' | 'neutral'

interface StatusCardProps {
  label:    string
  value:    string
  variant?: StatusCardVariant
  tooltip?: string
}

const variantStyles: Record<StatusCardVariant, { dot: string; badge: string }> = {
  ok:      { dot: 'bg-[var(--success)]',  badge: 'border-[var(--success)] text-[var(--success)]'  },
  warn:    { dot: 'bg-[var(--warning)]',  badge: 'border-[var(--warning)] text-[var(--warning)]'  },
  neutral: { dot: 'bg-[var(--text-muted)]', badge: 'border-[var(--border)] text-[var(--text-muted)]' },
}

export function StatusCard({ label, value, variant = 'neutral', tooltip }: StatusCardProps) {
  const styles = variantStyles[variant]

  const inner = (
    <Card className="flex-1 min-w-0 bg-[var(--surface)] border-[var(--border)] hover:border-[var(--brand-light)] transition-colors duration-150 cursor-default">
      <CardContent className="flex items-center gap-2.5 px-4 py-3">
        {/* 状态指示点 */}
        <span className={`shrink-0 w-2 h-2 rounded-full ${styles.dot}`} aria-hidden />

        <div className="flex-1 min-w-0 flex items-center justify-between gap-2">
          <span className="text-xs text-[var(--text-muted)] truncate">{label}</span>
          <Badge
            variant="outline"
            className={`shrink-0 text-xs font-medium px-2 py-0.5 ${styles.badge}`}
          >
            {value}
          </Badge>
        </div>
      </CardContent>
    </Card>
  )

  if (!tooltip) return inner

  return (
    <TooltipProvider delayDuration={300}>
      <Tooltip>
        <TooltipTrigger asChild className="flex-1 min-w-0">
          {inner}
        </TooltipTrigger>
        <TooltipContent
          side="bottom"
          className="bg-[var(--surface-high)] border-[var(--border)] text-[var(--text)] text-xs"
        >
          {tooltip}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}
