'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import { Archive, BookOpenText, ChevronDown, ChevronRight, Database, Folder, FolderOpen, MessageSquarePlus, MoreHorizontal, Pencil, Pin, Plus, Settings, Sparkles } from 'lucide-react'
import { usePathname, useRouter } from 'next/navigation'
import { createDataProjectSession, deleteDataProject, getFileInfo, getSessions, listDataProjects, updateDataProject } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { DataProjectInfo, FileInfo, Session } from '@/types'
import { ThemeToggle } from '@/components/ui/ThemeToggle'
import { BrandMark } from './BrandMark'
import { NewChatButton } from './NewChatButton'
import { SessionItem } from './SessionItem'

interface SidebarProps {
  onClose?: () => void
  preview?: { projectId: string; projects: DataProjectInfo[]; sessions: Session[] }
}

export function Sidebar({ onClose, preview }: SidebarProps = {}) {
  const currentPathname = usePathname()
  const pathname = preview ? `/database/${preview.projectId}` : currentPathname
  const router = useRouter()
  const { state, dispatch } = useAppContext()
  const { uploadedFile, uploadedFiles } = state
  const sessions = preview?.sessions ?? state.sessions
  const activeSessionId = preview ? preview.sessions[0]?.id ?? null : state.activeSessionId
  const restoringSessions = useRef<Set<string>>(new Set())
  const [projects, setProjects] = useState<DataProjectInfo[]>(() => preview?.projects ?? [])
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(preview?.projects.map(item => item.project_id)))
  const [pinnedProjects, setPinnedProjects] = useState<Set<string>>(new Set())
  const [menuProjectId, setMenuProjectId] = useState<string | null>(null)
  const [editingProjectId, setEditingProjectId] = useState<string | null>(null)
  const [editingProjectName, setEditingProjectName] = useState('')
  const [projectActionBusy, setProjectActionBusy] = useState<string | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)

  const navItems = [
    { href: '/dataspaces', label: '数据空间', icon: Database },
    { href: '/knowledge', label: '知识库', icon: BookOpenText },
    { href: '/settings', label: '系统设置', icon: Settings },
  ]

  useEffect(() => {
    if (preview) return
    try {
      const saved = JSON.parse(localStorage.getItem('opsmind-pinned-projects') ?? '[]') as string[]
      setPinnedProjects(new Set(saved))
    } catch { setPinnedProjects(new Set()) }
  }, [preview])

  useEffect(() => {
    if (preview) return
    let cancelled = false
    Promise.all([getSessions(), listDataProjects()])
      .then(([sessionList, projectList]) => {
        if (cancelled) return
        setLoadError(null)
        setProjects(projectList)
        setExpanded(current => current.size ? current : new Set(projectList.map(project => project.project_id)))
        dispatch({ type: 'SET_SESSIONS', sessions: sessionList })
      })
      .catch(() => { if (!cancelled) setLoadError('后端不可用，无法加载项目') })
    return () => { cancelled = true }
  }, [dispatch, pathname, preview])

  useEffect(() => {
    if (preview) return
    if (activeSessionId || sessions.length === 0) return
    dispatch({ type: 'SET_ACTIVE_SESSION', id: sessions[0].id })
  }, [activeSessionId, sessions, dispatch, preview])

  useEffect(() => {
    if (preview) return
    if (!activeSessionId) return
    const session = sessions.find(item => item.id === activeSessionId)
    if (!session?.has_file || uploadedFiles[activeSessionId] || uploadedFile?.sessionId === activeSessionId || restoringSessions.current.has(activeSessionId)) return
    restoringSessions.current.add(activeSessionId)
    getFileInfo(activeSessionId)
      .then(res => {
        const info: FileInfo = { name: res.filename, rows: res.rows, columns: res.columns, sessionId: activeSessionId, preview: res.preview, structure: res.structure }
        dispatch({ type: 'SET_UPLOADED_FILE', file: info })
      })
      .catch(() => dispatch({ type: 'CLEAR_UPLOADED_FILE', sessionId: activeSessionId }))
      .finally(() => restoringSessions.current.delete(activeSessionId))
  }, [activeSessionId, sessions, uploadedFiles, uploadedFile, dispatch, preview])

  const sessionsByProject = useMemo(() => {
    const grouped = new Map<string, typeof sessions>()
    for (const session of sessions) {
      if (!session.project_id) continue
      grouped.set(session.project_id, [...(grouped.get(session.project_id) ?? []), session])
    }
    return grouped
  }, [sessions])
  const looseSessions = sessions.filter(session => !session.project_id)
  const activeSession = sessions.find(session => session.id === activeSessionId)
  const pathProjectMatch = pathname.match(/^\/database\/([^/]+)$/)
  const currentProjectId = pathProjectMatch?.[1] ? decodeURIComponent(pathProjectMatch[1]) : activeSession?.project_id ?? null
  const orderedProjects = useMemo(() => [...projects].sort((left, right) => {
    const leftPinned = pinnedProjects.has(left.project_id) ? 1 : 0
    const rightPinned = pinnedProjects.has(right.project_id) ? 1 : 0
    return rightPinned - leftPinned
  }), [projects, pinnedProjects])

  const toggleProject = (projectId: string) => setExpanded(current => {
    const next = new Set(current)
    if (next.has(projectId)) next.delete(projectId); else next.add(projectId)
    return next
  })

  const navigate = (href: string) => { router.push(href); onClose?.() }

  const createProjectConversation = async (project: DataProjectInfo) => {
    if (projectActionBusy) return
    setProjectActionBusy(project.project_id); setLoadError(null); setMenuProjectId(null)
    try {
      const created = await createDataProjectSession(project.project_id, '新对话')
      dispatch({ type: 'ADD_SESSION', session: { id: created.session_id, name: created.name, created_at: new Date().toISOString(), has_file: false, project_id: project.project_id } })
      dispatch({ type: 'SET_ACTIVE_SESSION', id: created.session_id })
      setExpanded(current => new Set(current).add(project.project_id))
      navigate(`/chat?session=${encodeURIComponent(created.session_id)}`)
    } catch (problem) { setLoadError(problem instanceof Error ? problem.message : '无法在项目中新建对话') }
    finally { setProjectActionBusy(null) }
  }

  const beginRename = (project: DataProjectInfo) => {
    setEditingProjectId(project.project_id); setEditingProjectName(project.name); setMenuProjectId(null)
  }

  const commitRename = async (project: DataProjectInfo) => {
    const name = editingProjectName.trim()
    setEditingProjectId(null)
    if (!name || name === project.name) return
    try {
      const updated = await updateDataProject(project.project_id, { name })
      setProjects(current => current.map(item => item.project_id === project.project_id ? updated : item))
    } catch (problem) { setLoadError(problem instanceof Error ? problem.message : '项目重命名失败') }
  }

  const togglePinned = (projectId: string) => {
    setPinnedProjects(current => {
      const next = new Set(current)
      if (next.has(projectId)) next.delete(projectId); else next.add(projectId)
      localStorage.setItem('opsmind-pinned-projects', JSON.stringify([...next]))
      return next
    })
    setMenuProjectId(null)
  }

  const archiveProject = async (project: DataProjectInfo) => {
    setMenuProjectId(null)
    if (!window.confirm(`归档项目“${project.name}”？项目中的活动对话需要先删除。`)) return
    try {
      await deleteDataProject(project.project_id)
      setProjects(current => current.filter(item => item.project_id !== project.project_id))
    } catch (problem) { setLoadError(problem instanceof Error ? problem.message : '项目仍有活动对话，无法归档') }
  }

  return <aside inert={preview ? true : undefined} aria-label={preview ? '真实产品侧栏展示，操作请使用右侧工作区' : undefined} className="flex h-full w-[304px] shrink-0 flex-col overflow-hidden border-r border-[var(--layer-border)] bg-[var(--surface)]">
    <div className="flex shrink-0 items-center gap-3 border-b border-[var(--layer-border)] px-4 py-4">
      <BrandMark size={30} />
      <div className="min-w-0 flex-1"><div className="text-[15px] font-bold tracking-[-0.03em] text-[var(--text-bright)]">OpsMind</div><div className="mt-0.5 flex items-center gap-1 text-[11px] text-[var(--text-muted)]"><Sparkles size={11} />智能工作台</div></div>
      {onClose && <button onClick={onClose} title="收起侧边栏" className="rounded-lg p-1 text-sm text-[var(--text-muted)] hover:bg-[var(--card-bg)]">✕</button>}
    </div>

    <div className="flex min-h-0 flex-1 flex-col px-2.5 py-3">
      <div className="grid gap-1">
        <div className="px-1 pb-1"><NewChatButton projectId={currentProjectId} onError={setLoadError} /></div>
        {navItems.map(item => {
          const Icon = item.icon
          const active = pathname === item.href
          return <button key={item.href} onClick={() => navigate(item.href)} className={`flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-left text-[13px] font-semibold transition ${active ? 'border-[color-mix(in_srgb,var(--brand)_28%,transparent)] bg-[var(--brand-light)] text-[var(--text-bright)]' : 'border-transparent text-[var(--text)] hover:bg-[var(--card-bg)]'}`}><Icon size={15} />{item.label}</button>
        })}
      </div>

      <div className="mt-4 flex min-h-0 flex-1 flex-col border-t border-[var(--layer-border)] pt-3">
        <div className="flex items-center justify-between px-2 py-1.5 text-xs font-bold text-[var(--text-muted)]">
          <button onClick={() => navigate('/database')} className="hover:text-[var(--text-bright)]">项目</button>
          <button onClick={() => navigate('/database?create=1')} title="添加项目" className="grid h-7 w-7 place-items-center rounded-lg hover:bg-[var(--card-bg)] hover:text-[var(--brand)]"><Plus size={15} /></button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto pb-2">
          {loadError && <div className="mx-1 my-2 rounded-xl border border-red-400/25 bg-red-400/10 px-3 py-2 text-xs leading-5 text-[var(--error)]">{loadError}</div>}
          {!loadError && projects.length === 0 && <button onClick={() => navigate('/database?create=1')} className="mx-1 mt-2 flex w-[calc(100%-8px)] items-center gap-2 rounded-xl border border-dashed border-[var(--layer-border)] px-3 py-3 text-left text-xs text-[var(--text-muted)] hover:border-[var(--brand)] hover:text-[var(--brand)]"><Folder size={15} />添加第一个项目</button>}

          {orderedProjects.map(project => {
            const isOpen = expanded.has(project.project_id)
            const projectSessions = sessionsByProject.get(project.project_id) ?? []
            const activeProject = pathname === `/database/${project.project_id}` || sessions.find(session => session.id === activeSessionId)?.project_id === project.project_id
            return <div key={project.project_id} className="mt-1">
              <div className={`group relative flex items-center rounded-xl ${activeProject ? 'bg-[var(--card-bg)]' : 'hover:bg-[var(--card-bg)]'}`}>
                <button onClick={() => toggleProject(project.project_id)} className="grid h-9 w-8 shrink-0 place-items-center text-[var(--text-muted)]">{isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>
                {editingProjectId === project.project_id ? <input autoFocus value={editingProjectName} onChange={event => setEditingProjectName(event.target.value)} onBlur={() => void commitRename(project)} onKeyDown={event => { if (event.key === 'Enter') void commitRename(project); if (event.key === 'Escape') setEditingProjectId(null) }} className="mr-2 min-w-0 flex-1 rounded-lg border border-[var(--brand)] bg-[var(--bg)] px-2 py-1.5 text-xs text-[var(--text-bright)] outline-none" /> : <button onClick={() => navigate(`/database/${encodeURIComponent(project.project_id)}`)} className="flex min-w-0 flex-1 items-center gap-2 py-2 text-left"><Folder size={15} className={activeProject ? 'text-[var(--brand)]' : 'text-[var(--text-muted)]'} /><span className="truncate text-[13px] font-semibold text-[var(--text-bright)]">{project.name}</span>{pinnedProjects.has(project.project_id) && <Pin size={11} className="shrink-0 text-[var(--brand)]" />}<span className="ml-auto text-[10px] text-[var(--text-muted)] group-hover:hidden">{projectSessions.length}</span></button>}
                {editingProjectId !== project.project_id && <div className="mr-1 flex shrink-0 items-center opacity-0 transition group-hover:opacity-100">
                  <button disabled={projectActionBusy === project.project_id} onClick={() => void createProjectConversation(project)} title="在项目中新建对话" className="grid h-7 w-7 place-items-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--surface-high)] hover:text-[var(--brand)] disabled:opacity-40"><Plus size={14} /></button>
                  <button onClick={() => setMenuProjectId(current => current === project.project_id ? null : project.project_id)} title="项目选项" className="grid h-7 w-7 place-items-center rounded-lg text-[var(--text-muted)] hover:bg-[var(--surface-high)] hover:text-[var(--text-bright)]"><MoreHorizontal size={15} /></button>
                </div>}
                {menuProjectId === project.project_id && <div className="absolute right-1 top-9 z-30 w-40 rounded-xl border border-[var(--layer-border)] bg-[var(--surface-high)] p-1.5 shadow-2xl">
                  <ProjectMenuButton icon={<MessageSquarePlus size={14} />} label="新建对话" onClick={() => void createProjectConversation(project)} />
                  <ProjectMenuButton icon={<FolderOpen size={14} />} label="打开项目" onClick={() => { setMenuProjectId(null); navigate(`/database/${encodeURIComponent(project.project_id)}`) }} />
                  <ProjectMenuButton icon={<Pencil size={14} />} label="重命名" onClick={() => beginRename(project)} />
                  <ProjectMenuButton icon={<Pin size={14} />} label={pinnedProjects.has(project.project_id) ? '取消置顶' : '置顶项目'} onClick={() => togglePinned(project.project_id)} />
                  <div className="my-1 border-t border-[var(--layer-border)]" />
                  <ProjectMenuButton danger icon={<Archive size={14} />} label="归档项目" onClick={() => void archiveProject(project)} />
                </div>}
              </div>
              {isOpen && <div className="ml-6 border-l border-[var(--layer-border)] pl-1.5">{projectSessions.length === 0 ? <button onClick={() => navigate(`/database/${encodeURIComponent(project.project_id)}`)} className="w-full rounded-lg px-2.5 py-2 text-left text-[11px] text-[var(--text-muted)] hover:bg-[var(--card-bg)]">打开项目并开始调查</button> : projectSessions.slice(0, 6).map(session => <SessionItem key={session.id} session={session} isActive={session.id === activeSessionId} compact />)}</div>}
            </div>
          })}

          {looseSessions.length > 0 && <div className="mt-4"><div className="px-2 py-1 text-[11px] font-bold text-[var(--text-muted)]">临时对话</div>{looseSessions.slice(0, 8).map(session => <SessionItem key={session.id} session={session} isActive={session.id === activeSessionId} compact />)}</div>}
        </div>
      </div>
      {preview ? <p className="px-3 py-3 text-xs text-[var(--text-muted)]">合成项目 · 页面内演示</p> : <ThemeToggle />}
    </div>
  </aside>
}

function ProjectMenuButton({ icon, label, onClick, danger = false }: { icon: React.ReactNode; label: string; onClick: () => void; danger?: boolean }) {
  return <button onClick={onClick} className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-semibold hover:bg-[var(--card-bg)] ${danger ? 'text-[var(--error)]' : 'text-[var(--text)]'}`}>{icon}<span>{label}</span></button>
}
