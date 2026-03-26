'use client'

import type { ReactNode } from 'react'
import { Database, FileSpreadsheet, TableProperties } from 'lucide-react'
import { DataPreviewTable } from '@/components/ui/DataPreviewTable'
import type { DBQueryExport } from '@/types'

interface DBQueryExportCardProps {
  payload: DBQueryExport
}

export function DBQueryExportCard({ payload }: DBQueryExportCardProps) {
  const isInline = payload.mode === 'inline'

  return (
    <section
      style={{
        borderRadius: 'var(--radius-xl)',
        border: '1px solid color-mix(in srgb, var(--brand) 24%, var(--border))',
        background: 'color-mix(in srgb, var(--brand) 6%, var(--surface))',
        padding: '14px 16px',
        display: 'flex',
        flexDirection: 'column',
        gap: '12px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
        <div
          style={{
            width: '34px',
            height: '34px',
            borderRadius: '12px',
            display: 'grid',
            placeItems: 'center',
            background: 'color-mix(in srgb, var(--brand) 14%, transparent)',
            color: 'var(--brand)',
          }}
        >
          <Database size={16} />
        </div>

        <div style={{ flex: 1, minWidth: 0 }}>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '8px',
              flexWrap: 'wrap',
            }}
          >
            <strong style={{ fontSize: '14px', color: 'var(--text-bright)' }}>
              数据库查询结果
            </strong>
            <span
              style={{
                fontSize: '11px',
                padding: '2px 8px',
                borderRadius: '999px',
                background: 'rgba(255,255,255,0.06)',
                border: '1px solid var(--border)',
                color: 'var(--text-muted)',
              }}
            >
              {isInline ? '已内联加载' : '已导出为数据集'}
            </span>
          </div>
          <p style={{ margin: '4px 0 0', fontSize: '13px', color: 'var(--text-muted)' }}>
            {payload.message || `返回 ${payload.total_rows} 行，可继续围绕这份数据做分析。`}
          </p>
        </div>
      </div>

      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))',
          gap: '10px',
        }}
      >
        <InfoCell icon={<TableProperties size={13} />} label="结果规模" value={`${payload.total_rows} 行`} />
        <InfoCell icon={<FileSpreadsheet size={13} />} label="数据文件" value={payload.filename} title={payload.filename} />
        <InfoCell icon={<Database size={13} />} label="字段数" value={`${payload.columns.length} 列`} />
      </div>

      {payload.preview_rows.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <div style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
            预览（前 {Math.min(payload.preview_rows.length, 10)} 行）
          </div>
          <DataPreviewTable data={payload.preview_rows} rowLimit={10} />
          <div style={{ fontSize: '12px', color: 'var(--text-muted)', lineHeight: 1.6 }}>
            可继续说「分析这份数据」或「画图」。
          </div>
        </div>
      )}
    </section>
  )
}

function InfoCell({
  icon,
  label,
  value,
  title,
}: {
  icon: ReactNode
  label: string
  value: string
  title?: string
}) {
  return (
    <div
      title={title}
      style={{
        borderRadius: '14px',
        border: '1px solid var(--border)',
        background: 'rgba(255,255,255,0.04)',
        padding: '10px 12px',
        display: 'flex',
        flexDirection: 'column',
        gap: '6px',
        minWidth: 0,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: '6px', color: 'var(--text-subtle)', fontSize: '11px' }}>
        {icon}
        <span>{label}</span>
      </div>
      <div
        style={{
          fontSize: '13px',
          color: 'var(--text-bright)',
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {value}
      </div>
    </div>
  )
}
