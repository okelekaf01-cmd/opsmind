'use client'

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { flushSync } from 'react-dom'
import { useAppContext }                  from '@/lib/context'
import { extractResponseBlocks }          from '@/lib/responseBlocks'
import { useSSE }                         from '@/lib/useSSE'
import { createDataProjectSession, createSession, getSessions, stopChat } from '@/lib/api'
import type { AgentTraceEntry, ChartItem, DBQueryExport, PreprocessingIssues, TableItem, ToolCall } from '@/types'
import { ChatPanel }                      from '@/components/chat/ChatPanel'
import { MessageInput }                   from '@/components/chat/MessageInput'
import { StatusBar }                      from '@/components/chat/StatusBar'
import { WorkspaceToolbar }               from '@/components/chat/WorkspaceToolbar'
import { ProjectContextBar }              from '@/components/chat/ProjectContextBar'
import type { StreamingState }            from '@/components/chat/StreamingMessage'
import { DesktopWorkbench }               from '@/components/desktop/DesktopWorkbench'
import type { QueryMode }                 from '@/lib/useSSE'
import { getDesktopBridge }               from '@/lib/desktopBridge'
import { collaborationApi } from '@/lib/collaboration-api'

// 禁用预渲染：避免 Next.js 16 把 chat 页缓存为静态 HTML（s-maxage=31536000）
// 导致部署后请求命中旧预渲染产物，新代码不生效
export const dynamic = 'force-dynamic'

// ── helpers ───────────────────────────────────────────────────

function nowHHMM() {
  const d = new Date()
  return `${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}`
}

function applyToolProgress(tools: ToolCall[], nextTool: ToolCall): ToolCall[] {
  const existingIndex = tools.findIndex(tool => tool.name === nextTool.name)
  if (existingIndex === -1) {
    return [...tools, nextTool]
  }

  const updated = [...tools]
  updated[existingIndex] = {
    ...updated[existingIndex],
    ...nextTool,
  }
  return updated
}

function appendAgentTrace(traces: AgentTraceEntry[], nextTrace: AgentTraceEntry): AgentTraceEntry[] {
  const normalized: AgentTraceEntry = {
    ...nextTrace,
    message: nextTrace.message?.trim() || '',
  }
  if (!normalized.message) return traces

  const previous = traces[traces.length - 1]
  if (
    previous &&
    previous.message === normalized.message &&
    previous.phase === normalized.phase &&
    previous.level === normalized.level
  ) {
    return traces
  }

  return [...traces, normalized]
}

function appendUniqueItems<T extends { filename: string; url: string; ref?: string }>(
  existingItems: T[],
  incomingItems: T[],
): T[] {
  const merged: T[] = []
  const seen = new Set<string>()

  for (const item of [...existingItems, ...incomingItems]) {
    const keyParts = [item.ref, item.filename, item.url].filter(Boolean)
    const key = keyParts.length > 0
      ? keyParts.join('::')
      : JSON.stringify(item)
    if (seen.has(key)) continue
    seen.add(key)
    merged.push(item)
  }

  return merged
}

function hasPreprocessingIssues(issues?: PreprocessingIssues): boolean {
  if (!issues) return false
  return (
    issues.auto_applied.length > 0 ||
    issues.ask_issues.length > 0 ||
    issues.inform_issues.length > 0
  )
}

const EMPTY_STREAMING: StreamingState = {
  statusMessage: '正在思考中...',
  content: '',
  tools:   [],
  blocks:  [],
  agentTrace: [],
  charts:  [],
  tables:  [],
  error:   false,
}

type SessionStreamingState = StreamingState & {
  sessionId: string
  mode: QueryMode
}

type WorkspacePanel = 'tools' | 'status' | null

// ── Module-level SSE store（组件 mount/unmount 不影响连接） ────
// ChatPage 在 Next.js 路由切换时会 unmount，但 SSE stream 应该继续跑。
// 此 store 存在模块作用域，不受 React 生命周期控制。
const _globalStream = (() => {
  type DoneP = { verified?: boolean; packId?: string; executionMode?: string; toolCallsLog?: unknown[] }
  let _state: SessionStreamingState | null = null
  let _abortController: AbortController | null = null
  let _sessionId: string | null = null
  let _currentQuery = ''
  let _currentMode: QueryMode = 'auto'
  let _donePayload: DoneP = {}
  const _listeners = new Set<() => void>()

  const notifyDesktopTaskState = () => {
    getDesktopBridge()?.setTaskRunning(Boolean(_state && !_state.error))
  }

  return {
    get state() { return _state },
    set state(v) { _state = v },
    get abortController() { return _abortController },
    set abortController(v) { _abortController = v },
    get sessionId() { return _sessionId },
    set sessionId(v) { _sessionId = v },
    get currentQuery() { return _currentQuery },
    set currentQuery(v) { _currentQuery = v },
    get currentMode() { return _currentMode },
    set currentMode(v) { _currentMode = v },
    get donePayload() { return _donePayload },
    set donePayload(v) { _donePayload = v },
    subscribe(fn: () => void) {
      _listeners.add(fn)
      return () => { _listeners.delete(fn) }
    },
    setState(updater: SessionStreamingState | null | ((prev: SessionStreamingState | null) => SessionStreamingState | null)) {
      _state = typeof updater === 'function' ? updater(_state) : updater
      notifyDesktopTaskState()
      _listeners.forEach(fn => fn())
    },
    reset() {
      _state = null
      _abortController = null
      _sessionId = null
      _currentQuery = ''
      _currentMode = 'auto'
      _donePayload = {}
      notifyDesktopTaskState()
      _listeners.forEach(fn => fn())
    },
  }
})()

async function cancelDesktopTask(): Promise<void> {
  const sessionId = _globalStream.sessionId
  _globalStream.abortController?.abort()
  _globalStream.abortController = null
  try {
    if (sessionId) await stopChat(sessionId)
  } catch {
    // The host is closing; locally aborting the stream prevents a late renderer update.
  } finally {
    _globalStream.reset()
  }
}

// 浏览器标签页关闭时清理
if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', () => {
    _globalStream.abortController?.abort()
    _globalStream.reset()
  })
}

// ── Page ──────────────────────────────────────────────────────

export default function ChatPage() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const { state, dispatch } = useAppContext()
  const { send }            = useSSE()

  // 用 useSyncExternalStore 订阅模块级 store，组件 remount 时自动恢复
  const streaming = useSyncExternalStore(
    _globalStream.subscribe,
    () => _globalStream.state,
  )
  const [activePanel,   setActivePanel]   = useState<WorkspacePanel>(null)
  const [modelPreset,  setModelPreset]  = useState<'fast' | 'deep' | 'pro'>('fast')
  const [attachToast, setAttachToast] = useState<string | null>(null)
  const creatingDesktopSessionRef = useRef(false)

  useEffect(() => {
    const active = state.sessions.find(session => session.id === state.activeSessionId)
    if (!active?.project_id || searchParams.get('mode') === 'investigate') return
    let alive = true
    void collaborationApi(active.project_id, active.id).state().then(value => {
      if (alive && value.turns.length) router.replace(`/database/${encodeURIComponent(active.project_id!)}?conversation=${encodeURIComponent(active.id)}`)
    }).catch(() => undefined)
    return () => { alive = false }
  }, [state.activeSessionId, state.sessions, router, searchParams])

  useEffect(() => {
    const sessionId = searchParams.get('session')
    if (!sessionId) return
    let cancelled = false
    void getSessions().then(sessions => {
      if (cancelled) return
      dispatch({ type: 'SET_SESSIONS', sessions })
      if (sessions.some(session => session.id === sessionId)) dispatch({ type: 'SET_ACTIVE_SESSION', id: sessionId })
    }).catch(() => undefined)
    return () => { cancelled = true }
  }, [searchParams, dispatch])

  // 标识当前正在流式的会话（防止跨会话污染）
  // 使用 store.sessionId 而非 local ref
  const streamingSessionRef = _globalStream
  // done 事件携带的可信凭证字段
  // 使用 store.donePayload

  // commitStreaming 现在写模块 store
  const commitStreaming = useCallback((
    updater: SessionStreamingState | null | ((prev: SessionStreamingState | null) => SessionStreamingState | null),
  ) => {
    _globalStream.setState(updater)
  }, [])

  // ── 发送消息 ─────────────────────────────────────────────────
  const handleSend = useCallback((query: string, mode: QueryMode = 'auto') => {
    const sid = state.activeSessionId
    // 用 ref 而非 state 做判断：commitStreaming 会同步更新 ref，
    // 防止 React 批量更新期间两次调用都通过 streaming===null 的检查
    if (!sid) return
    if (_globalStream.state !== null) return

    _globalStream.currentQuery = query
    _globalStream.currentMode = mode
    _globalStream.sessionId = sid

    // 1. 添加用户消息到 context
    dispatch({
      type: 'ADD_MESSAGE',
      message: {
        id:         crypto.randomUUID(),
        session_id: sid,
        role:       'user',
        content:    query,
        timestamp:  nowHHMM(),
      },
    })

    // 2. 初始化流式状态
    commitStreaming({ ...EMPTY_STREAMING, sessionId: sid, mode })
    dispatch({ type: 'SET_STREAMING', isStreaming: true })

    // 3. 发起 SSE
    const ac = new AbortController()
    _globalStream.abortController = ac

    send(
      sid,
      query,
      {
        onMessage(msg) {
          if (_globalStream.sessionId !== sid) return
          if (msg.event === 'done') {
            const d = msg.data as Record<string, unknown>
            _globalStream.donePayload = {
              verified:      d.verified as boolean | undefined,
              packId:        d.pack_id as string | undefined,
              executionMode: d.execution_mode as string | undefined,
              toolCallsLog:  d.tool_calls_log as unknown[] | undefined,
            }
            return
          }
          if (msg.event === 'error') {
            commitStreaming(prev => prev ? {
              ...prev,
              error: true,
              errorMessage: msg.data.message,
            } : prev)
            dispatch({ type: 'SET_STREAMING', isStreaming: false })
            return
          }
          commitStreaming(prev => {
            if (!prev) return prev
            switch (msg.event) {
              case 'status':
                return { ...prev, statusMessage: msg.data.message }

              case 'tool':
                return {
                  ...prev,
                  tools: applyToolProgress(prev.tools, msg.data),
                }

              case 'agent_trace':
                return {
                  ...prev,
                  agentTrace: appendAgentTrace(prev.agentTrace, msg.data),
                }

              case 'token':
                return {
                  ...prev,
                  statusMessage: '正在生成回答...',
                  content: prev.content + msg.data.content,
                }

              case 'blocks':
              case 'response_blocks':
                return {
                  ...prev,
                  blocks: extractResponseBlocks(msg.data),
                }

              case 'intent': {
                // 降级方案：根据 intent 合成工具调用列表
                const toolName: string =
                  msg.data.primary === 'DATA'
                    ? 'analyze_data'
                    : 'query_knowledge_base'
                return {
                  ...prev,
                  statusMessage:
                    msg.data.primary === 'DATA'
                      ? '正在分析数据结构...'
                      : '正在检索并组织回答...',
                  intent: msg.data.primary,
                  logic:  msg.data.logic,
                  domain: msg.data.domain,
                  tools:  prev.tools.length === 0
                    ? [{ name: toolName, status: 'running' as const }]
                    : prev.tools,
                }
              }

              case 'charts': {
                const newCharts = (msg.data.files as ChartItem[]) ?? []
                return {
                  ...prev,
                  charts: appendUniqueItems(prev.charts, newCharts),
                }
              }

              case 'tables': {
                const newTables = (msg.data.files as TableItem[]) ?? []
                return {
                  ...prev,
                  tables: appendUniqueItems(prev.tables, newTables),
                }
              }

              default:
                break
            }

            if ((msg.event as string) === 'preprocessing_issues') {
              return {
                ...prev,
                preprocessingIssues: msg.data as unknown as PreprocessingIssues,
              }
            }

            if ((msg.event as string) === 'db_query_export') {
              return {
                ...prev,
                dbQueryExport: msg.data as unknown as DBQueryExport,
              }
            }

            return prev
          })
        },

        onDone() {
          finalize(sid)
        },

        onError(errMsg) {
          commitStreaming(prev => prev ? {
            ...prev,
            error: true,
            errorMessage: errMsg,
          } : prev)
          dispatch({ type: 'SET_STREAMING', isStreaming: false })
        },
      },
      ac.signal,
      modelPreset,
      mode,
    )
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state.activeSessionId, modelPreset, dispatch, send])

  // ── 流式完成 → 写入 context ──────────────────────────────────
  const finalize = useCallback((sid: string) => {
    const prev = _globalStream.state
    if (!prev) return
    if (prev.sessionId !== sid) return
    if (prev.error) {
      dispatch({ type: 'SET_STREAMING', isStreaming: false })
      _globalStream.sessionId = null
      return
    }

    const tools: ToolCall[] = prev.tools.map(t =>
      t.status === 'running' ? { ...t, status: 'done' as const } : t
    )

    const hasRenderableResult =
      prev.blocks.length > 0 ||
      prev.content.trim().length > 0 ||
      prev.charts.length > 0 ||
      prev.tables.length > 0 ||
      tools.length > 0 ||
      prev.agentTrace.length > 0 ||
      hasPreprocessingIssues(prev.preprocessingIssues) ||
      Boolean(prev.dbQueryExport)

    if (!hasRenderableResult) {
      flushSync(() => commitStreaming(null))
      dispatch({ type: 'SET_STREAMING', isStreaming: false })
      _globalStream.sessionId = null
      return
    }

    // 先用 flushSync 同步清除 streaming，确保 StreamingMessage 先从 DOM 移除，
    // 再向 context 添加 MessageBubble，防止两者同时渲染导致答案重复
    flushSync(() => commitStreaming(null))
    dispatch({
      type: 'ADD_MESSAGE',
      message: {
        id:         crypto.randomUUID(),
        session_id: sid,
        role:       'assistant',
        content:    prev.content,
        timestamp:  nowHHMM(),
        intent:     prev.intent as 'CHAT' | 'RAG' | 'DATA' | 'MIXED' | undefined,
        logic:      prev.logic,
        domain:     prev.domain,
        blocks:     prev.blocks.length > 0 ? prev.blocks : undefined,
        tools:      tools.length > 0 ? tools : undefined,
        agentTrace: prev.agentTrace.length > 0 ? prev.agentTrace : undefined,
        charts:     prev.charts.length > 0 ? prev.charts : undefined,
        tables:     prev.tables.length > 0 ? prev.tables : undefined,
        preprocessingIssues: hasPreprocessingIssues(prev.preprocessingIssues)
          ? prev.preprocessingIssues
          : undefined,
        dbQueryExport:  prev.dbQueryExport,
        verified:       _globalStream.donePayload.verified,
        packId:         _globalStream.donePayload.packId,
        executionMode:  _globalStream.donePayload.executionMode,
        toolCallsLog:   _globalStream.donePayload.toolCallsLog as import('@/types').ToolCallLogEntry[] | undefined,
      },
    })
    _globalStream.donePayload = {}
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
    _globalStream.sessionId = null
  }, [dispatch])

  // ── 停止生成 ─────────────────────────────────────────────────
  // 三步走：(1) 通知后端释放 session 锁 + 设置 cancel flag
  //       (2) abort 本地 SSE 连接
  //       (3) UI 立即恢复可输入状态
  // 后端 ReAct 循环会在下一轮检查时退出（最多 1-3 秒），但锁已立即释放，
  // 用户可马上发新问题，不必等老 task 真正结束。
  const handleStop = useCallback(() => {
    const sid = _globalStream.sessionId
    if (sid) stopChat(sid)  // fire-and-forget：不 await，避免阻塞 UI
    _globalStream.abortController?.abort()
    _globalStream.abortController = null
    commitStreaming(prev => prev ? {
      ...prev,
      error: true,
      errorMessage: '已停止生成',
    } : prev)
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
  }, [commitStreaming, dispatch])

  // ── 重新发送 ─────────────────────────────────────────────────
  const handleRetry = useCallback(() => {
    const sid = _globalStream.state?.sessionId
    if (sid) stopChat(sid)  // 通知后端取消旧 task，防止旧结果污染新请求
    _globalStream.abortController?.abort()
    _globalStream.abortController = null
    commitStreaming(null)
    dispatch({ type: 'SET_STREAMING', isStreaming: false })
    if (_globalStream.currentQuery) {
      // 等本轮渲染后重发，避免 streaming 状态竞争
      setTimeout(() => handleSend(_globalStream.currentQuery, _globalStream.currentMode), 0)
    }
  }, [commitStreaming, handleSend, dispatch])

  const handleTogglePanel = useCallback((panel: Exclude<WorkspacePanel, null>) => {
    setActivePanel(prev => (prev === panel ? null : panel))
  }, [])

  const handleOpenKnowledgeBase = useCallback(() => {
    router.push('/knowledge')
  }, [router])

  const visibleStreaming =
    streaming && streaming.sessionId === state.activeSessionId ? streaming : null
  const isStreamingForActiveSession =
    visibleStreaming !== null && !visibleStreaming.error
  const hasBackgroundStreaming =
    streaming !== null &&
    !streaming.error &&
    streaming.sessionId !== state.activeSessionId
  const inputDisabled =
    !state.activeSessionId || hasBackgroundStreaming || Boolean(visibleStreaming?.error)
  const inputDisabledReason =
    !state.activeSessionId
      ? '请先选择或新建一个对话'
      : hasBackgroundStreaming
      ? '另一个对话正在生成，请切回该对话等待完成'
      : visibleStreaming?.error
      ? '当前会话处于错误态，请先重试或停止后再发送'
      : undefined

  const activeSession = state.sessions.find(session => session.id === state.activeSessionId) ?? null
  const activeFile = state.activeSessionId ? state.uploadedFiles[state.activeSessionId] ?? null : null
  const latestSavedTrace = [...(state.activeSessionId ? state.messages[state.activeSessionId] ?? [] : [])]
    .reverse()
    .find(message => message.agentTrace && message.agentTrace.length > 0)?.agentTrace ?? []
  const desktopTrace = visibleStreaming?.agentTrace ?? latestSavedTrace

  useEffect(() => {
    if (!getDesktopBridge()) return

    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return
      if (event.shiftKey && event.key.toLowerCase() === 'n') {
        event.preventDefault()
        if (_globalStream.state !== null || creatingDesktopSessionRef.current) return
        creatingDesktopSessionRef.current = true
        const create = activeSession?.project_id
          ? createDataProjectSession(activeSession.project_id, '新任务')
          : createSession('新任务')
        void create
          .then(res => {
            dispatch({ type: 'ADD_SESSION', session: { id: res.session_id, name: res.name, created_at: new Date().toISOString(), has_file: false, project_id: res.project_id ?? activeSession?.project_id ?? null } })
            dispatch({ type: 'SET_ACTIVE_SESSION', id: res.session_id })
          })
          .catch(() => {
            setAttachToast('新建任务失败，请检查服务状态后重试')
            setTimeout(() => setAttachToast(null), 3000)
          })
          .finally(() => { creatingDesktopSessionRef.current = false })
      }
      if (!event.shiftKey && event.key.toLowerCase() === 'l') {
        event.preventDefault()
        document.querySelector<HTMLTextAreaElement>('[data-opsmind-message-input]')?.focus()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [dispatch, activeSession?.project_id])

  useEffect(() => {
    const bridge = getDesktopBridge()
    if (!bridge) return

    const cancelAndClear = async () => {
      await cancelDesktopTask()
      dispatch({ type: 'SET_STREAMING', isStreaming: false })
    }
    const removePrepareQuit = bridge.onPrepareQuit?.(cancelAndClear)
    return () => {
      removePrepareQuit?.()
    }
  }, [dispatch])

  const workbench = (
    <div style={{
      flex:          1,
      display:       'flex',
      flexDirection: 'column',
      overflow:      'hidden',
    }}>
      <StatusBar modelPreset={modelPreset} />
      <ProjectContextBar />
      <WorkspaceToolbar
        activePanel={activePanel}
        onToggle={handleTogglePanel}
      />
      <ChatPanel
        streaming={visibleStreaming}
        onRetry={handleRetry}
      />
      <MessageInput
        isStreaming={isStreamingForActiveSession}
        disabled={inputDisabled}
        disabledReason={inputDisabledReason}
        modelPreset={modelPreset}
        onModelPresetChange={setModelPreset}
        onSend={handleSend}
        onStop={handleStop}
        onOpenKnowledgeBase={handleOpenKnowledgeBase}
      />

      {/* F8: 自动挂载成功 toast */}
      {attachToast && (
        <div style={{
          position: 'fixed', bottom: '28px', right: '28px', zIndex: 9999,
          background: 'var(--surface-high)', border: '1px solid var(--layer-border)',
          borderRadius: '14px', padding: '12px 18px',
          boxShadow: '0 8px 24px rgba(0,0,0,0.28)',
          display: 'flex', alignItems: 'center', gap: '10px',
          fontSize: '13px', color: 'var(--text-bright)',
        }}>
          <span style={{ color: 'var(--success)' }}>✓</span>
          {attachToast}
        </div>
      )}
    </div>
  )

  return (
    <DesktopWorkbench
      session={activeSession}
      file={activeFile}
      traces={desktopTrace}
      isTaskRunning={Boolean(streaming && !streaming.error)}
    >
      {workbench}
    </DesktopWorkbench>
  )
}
