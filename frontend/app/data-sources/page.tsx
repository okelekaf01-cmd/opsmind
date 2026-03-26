'use client'

import type { CSSProperties } from 'react'
import { Database, Files } from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import { DBConnectionPanel } from '@/components/sidebar/DBConnectionPanel'
import { FileUploadZone } from '@/components/sidebar/FileUploadZone'
import { useAppContext } from '@/lib/context'

export default function DataSourcesPage() {
  const { state } = useAppContext()
  const activeSession = state.sessions.find(session => session.id === state.activeSessionId) ?? null

  return (
    <AppShell>
      <div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 40px' }}>
        <div style={{ maxWidth: '1040px', margin: '0 auto', display: 'grid', gap: '22px' }}>
          <header style={{ display: 'grid', gap: '8px' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: '13px', letterSpacing: '0.12em' }}>
              DATA SOURCES
            </div>
            <h1 style={{ margin: 0, color: 'var(--text-bright)', fontSize: '34px', letterSpacing: '-0.04em' }}>
              数据源
            </h1>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px', lineHeight: 1.7 }}>
              当前会话：{activeSession?.name ?? '尚未选择会话'}。在这里管理本次分析使用的文件数据与数据库连接。
            </p>
          </header>

          <section style={cardStyle}>
            <div style={cardHeaderStyle}>
              <div style={iconWrapStyle}><Files size={16} /></div>
              <div>
                <div style={cardTitleStyle}>文件数据源</div>
                <div style={cardDescStyle}>上传 CSV / Excel 文件并将其附着到当前会话。</div>
              </div>
            </div>
            <FileUploadZone />
          </section>

          <section style={cardStyle}>
            <div style={cardHeaderStyle}>
              <div style={iconWrapStyle}><Database size={16} /></div>
              <div>
                <div style={cardTitleStyle}>数据库连接</div>
                <div style={cardDescStyle}>管理当前会话的数据库配置，支持测试连接与断开。</div>
              </div>
            </div>
            <DBConnectionPanel />
          </section>
        </div>
      </div>
    </AppShell>
  )
}

const cardStyle: CSSProperties = {
  borderRadius: '24px',
  border: '1px solid var(--layer-border)',
  background: 'color-mix(in srgb, var(--surface) 88%, transparent)',
  padding: '20px',
  display: 'grid',
  gap: '16px',
}

const cardHeaderStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
}

const iconWrapStyle: CSSProperties = {
  width: '38px',
  height: '38px',
  borderRadius: '14px',
  display: 'grid',
  placeItems: 'center',
  background: 'rgba(255,255,255,0.05)',
  color: 'var(--brand)',
}

const cardTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontWeight: 700,
  fontSize: '16px',
}

const cardDescStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
  marginTop: '2px',
}
