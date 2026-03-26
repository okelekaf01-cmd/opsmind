'use client'

import { ScrollArea, ScrollBar } from '@/components/ui/scroll-area'
import { cn } from '@/lib/utils'

interface DataPreviewTableProps {
  data: Record<string, unknown>[]
  className?: string
  rowLimit?: number
}

export function DataPreviewTable({ data, className, rowLimit = 5 }: DataPreviewTableProps) {
  if (data.length === 0) return null
  const columns = Object.keys(data[0])

  return (
    <ScrollArea className={cn('rounded-md border border-[var(--border)]', className)}>
      <div className="max-h-[160px]">
        <table className="w-full text-xs">
          <thead className="sticky top-0 z-10 bg-[var(--surface-high)]">
            <tr>
              {columns.map(col => (
                <th
                  key={col}
                  className="border-b border-[var(--border)] px-2.5 py-1.5 text-left font-medium text-[var(--text-muted)] whitespace-nowrap"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.slice(0, rowLimit).map((row, i) => (
              <tr
                key={i}
                className="border-b border-[var(--border)] last:border-0 hover:bg-[var(--surface-high)] transition-colors"
              >
                {columns.map(col => (
                  <td
                    key={col}
                    className="max-w-[100px] truncate px-2.5 py-1.5 text-[var(--text)]"
                    title={String(row[col] ?? '')}
                  >
                    {String(row[col] ?? '—')}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ScrollBar orientation="horizontal" />
    </ScrollArea>
  )
}
