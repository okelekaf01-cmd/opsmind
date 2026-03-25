'use client'

import { AnimatePresence, motion } from 'framer-motion'
import { Activity, Database, SlidersHorizontal } from 'lucide-react'
import { KnowledgeUploadZone } from '@/components/sidebar/KnowledgeUploadZone'
import { SidebarChartSettings } from '@/components/sidebar/SidebarChartSettings'
import { SidebarSessionTools } from '@/components/sidebar/SidebarSessionTools'
import { SidebarSystemStatus } from '@/components/sidebar/SidebarSystemStatus'

type PanelKey = 'knowledge' | 'tools' | 'status'

interface WorkspaceToolbarProps {
  activePanel: PanelKey | null
  onToggle: (panel: PanelKey) => void
}

const PANEL_META: Array<{
  key: PanelKey
  label: string
  icon: typeof Database
  description: string
}> = [
  {
    key: 'knowledge',
    label: '知识库',
    icon: Database,
    description: '管理共享知识文档与检索状态',
  },
  {
    key: 'tools',
    label: '工具',
    icon: SlidersHorizontal,
    description: '图表路径、对话管理等辅助操作',
  },
  {
    key: 'status',
    label: '状态',
    icon: Activity,
    description: '查看当前会话与系统运行信号',
  },
]

export function WorkspaceToolbar({
  activePanel,
  onToggle,
}: WorkspaceToolbarProps) {
  return (
    <div
      style={{
        padding: '12px 24px 0',
        flexShrink: 0,
        background: 'var(--bg)',
      }}
    >
      <div style={{ maxWidth: '1040px', margin: '0 auto', display: 'flex', flexDirection: 'column', gap: '12px' }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: '10px',
            overflowX: 'auto',
            paddingBottom: '2px',
          }}
        >
          {PANEL_META.map(item => {
            const Icon = item.icon
            const active = activePanel === item.key
            return (
              <button
                key={item.key}
                onClick={() => onToggle(item.key)}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '9px',
                  borderRadius: '999px',
                  border: active
                    ? '1px solid color-mix(in srgb, var(--brand) 24%, transparent)'
                    : '1px solid var(--input-border)',
                  background: active
                    ? 'color-mix(in srgb, var(--brand) 10%, transparent)'
                    : 'color-mix(in srgb, var(--surface) 78%, transparent)',
                  color: active ? 'var(--text-bright)' : 'var(--text)',
                  padding: '10px 14px',
                  fontSize: '13px',
                  fontWeight: 600,
                  whiteSpace: 'nowrap',
                  cursor: 'pointer',
                  transition: 'all 0.18s ease',
                  boxShadow: active ? '0 12px 28px rgba(0,0,0,0.05)' : 'none',
                }}
              >
                <Icon size={14} />
                <span>{item.label}</span>
                <span
                  style={{
                    fontSize: '11px',
                    color: active ? 'var(--text)' : 'var(--text-muted)',
                    opacity: 0.85,
                  }}
                >
                  {active ? '收起' : '展开'}
                </span>
              </button>
            )
          })}
        </div>

        <AnimatePresence initial={false}>
          {activePanel && (
            <motion.div
              key={activePanel}
              initial={{ opacity: 0, y: -8, height: 0 }}
              animate={{ opacity: 1, y: 0, height: 'auto' }}
              exit={{ opacity: 0, y: -8, height: 0 }}
              transition={{ duration: 0.22, ease: 'easeOut' }}
              style={{
                overflow: 'hidden',
              }}
            >
              <div
                style={{
                  border: '1px solid var(--input-border)',
                  borderRadius: '24px',
                  background: 'color-mix(in srgb, var(--surface) 86%, transparent)',
                  boxShadow: '0 18px 54px rgba(0,0,0,0.06)',
                  overflow: 'hidden',
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'baseline',
                    justifyContent: 'space-between',
                    gap: '16px',
                    padding: '16px 18px 12px',
                    borderBottom: '1px solid var(--layer-border)',
                  }}
                >
                  <div>
                    <div
                      style={{
                        color: 'var(--text-bright)',
                        fontSize: '16px',
                        fontWeight: 700,
                        letterSpacing: '-0.02em',
                      }}
                    >
                      {PANEL_META.find(item => item.key === activePanel)?.label}
                    </div>
                    <div
                      style={{
                        color: 'var(--text-muted)',
                        fontSize: '12px',
                        marginTop: '4px',
                        lineHeight: 1.6,
                      }}
                    >
                      {PANEL_META.find(item => item.key === activePanel)?.description}
                    </div>
                  </div>

                  <button
                    onClick={() => onToggle(activePanel)}
                    style={{
                      border: 'none',
                      background: 'transparent',
                      color: 'var(--text-muted)',
                      fontSize: '12px',
                      fontWeight: 600,
                      cursor: 'pointer',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    收起
                  </button>
                </div>

                <div style={{ padding: '8px 6px 12px' }}>
                  {activePanel === 'knowledge' && <KnowledgeUploadZone />}
                  {activePanel === 'tools' && (
                    <>
                      <SidebarSessionTools defaultOpen />
                      <SidebarChartSettings defaultOpen />
                    </>
                  )}
                  {activePanel === 'status' && <SidebarSystemStatus defaultOpen />}
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  )
}
