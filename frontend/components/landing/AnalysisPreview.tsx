'use client'

import { useEffect, useRef, useState, type ComponentProps } from 'react'
import { ChevronRight, Database } from 'lucide-react'
import { AnalyticsWorkspace } from '@/components/database/AnalyticsWorkspace'
import { Sidebar } from '@/components/sidebar/Sidebar'
import { createAnalysisPreview, PREVIEW_PROJECT_ID } from './analysis-preview-data'
import styles from './AnalysisPreview.module.css'

const SIDEBAR: NonNullable<NonNullable<ComponentProps<typeof Sidebar>>['preview']> = {
  projectId: PREVIEW_PROJECT_ID,
  projects: [
    { project_id: PREVIEW_PROJECT_ID, name: '收入复盘', description: '订单与退款的收入分析', source_kind: 'dataspace', table_count: 2, session_count: 2, created_at: '2026-09-01T00:00:00Z', updated_at: '2026-10-21T00:00:00Z' },
    { project_id: 'demo-channels', name: '渠道经营分析', description: '合成项目展示', source_kind: 'dataspace', table_count: 3, session_count: 0, created_at: '2026-09-01T00:00:00Z', updated_at: '2026-10-21T00:00:00Z' },
  ],
  sessions: [
    { id: 'demo-session-revenue', name: '这次收入变化来自哪里？', project_id: PREVIEW_PROJECT_ID, has_file: false, created_at: '2026-10-21T02:30:00Z' },
    { id: 'demo-session-refunds', name: '核对退款统计口径', project_id: PREVIEW_PROJECT_ID, has_file: false, created_at: '2026-10-20T02:30:00Z' },
  ],
}
const VIEWS = [
  { id: 'results', label: '查看看板', description: '查看收入与渠道贡献，从变化发起调查。' },
  { id: 'definition', label: '核对口径', description: '核对字段映射与确认版本。公开演示使用固定收入口径。' },
  { id: 'evidence', label: '展开证据', description: '展开口径、质量检查与 SQL。这里展示的是预置合成案例。' },
  { id: 'playbook', label: '重跑方法', description: '保留原结果，按新期间重跑。示例支持 9 月与 10 月的 1–14 日对比 15–28 日。' },
] as const
type View = typeof VIEWS[number]['id']

export default function AnalysisPreview({ workbenchHref = '/login' }: { workbenchHref?: string }) {
  const [preview] = useState(createAnalysisPreview)
  const [view, setView] = useState<View>('results')
  const viewport = useRef<HTMLDivElement>(null)

  useEffect(() => {
    viewport.current?.scrollTo({ top: 0, behavior: 'auto' })
    if (view === 'evidence') {
      const evidence = viewport.current?.querySelector<HTMLDetailsElement>('[data-analytics-section="evidence"]')
      if (evidence) evidence.open = true
    }
  }, [view])

  return <div className={styles.showcase} data-ui>
    <div className={styles.frame}>
      <div className={styles.sidebar}><Sidebar preview={SIDEBAR} /></div>
      <div className={styles.project}>
        <header className={styles.projectHeader}>
          <div className={styles.breadcrumb}><span>数据项目</span><ChevronRight size={13} /><span>收入复盘</span></div>
          <div className={styles.projectTitle}><h2>收入复盘</h2><span><Database size={12} />DataSpace · orders / refunds</span></div>
          <a href={workbenchHref} className={styles.openWorkbench}>进入工作台<ChevronRight size={13} /></a>
        </header>
        <div className={styles.projectTabs} aria-label="当前产品位置">
          <span className={styles.activeTab}>指标与看板</span>
          {['数据概览', '数据源', '表与关系', '历史会话'].map(label => <span key={label} className={styles.inactiveTab}>{label}</span>)}
          <span className={styles.demoLabel}>合成数据演示</span>
        </div>
        <div id="landing-real-workspace" ref={viewport} className={styles.viewport} data-preview-view={view} tabIndex={0} aria-label="收入分析示例工作区，可滚动查看并操作合成案例">
          <AnalyticsWorkspace key={view} projectId={PREVIEW_PROJECT_ID} client={preview.client} initialData={preview.initialData} displayTimeZone="Asia/Shanghai" />
        </div>
        <div className={styles.statusBar}><span>收入分析项目 · 示例数据</span><span>工作区内可滚动</span></div>
      </div>
    </div>
    <div className={styles.guide} aria-label="产品展示视角">
      {VIEWS.map(item => <button key={item.id} type="button" aria-pressed={view === item.id} aria-controls="landing-real-workspace" onClick={() => setView(item.id)}>{item.label}</button>)}
    </div>
    <p className={styles.caption} aria-live="polite">{VIEWS.find(item => item.id === view)?.description}</p>
    <p className={styles.disclosure}>合成数据演示，侧栏仅供预览。操作仅在本页生效，不连接数据库或模型，刷新页面后重置。</p>
  </div>
}
