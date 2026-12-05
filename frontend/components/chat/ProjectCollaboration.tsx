'use client'

import { cloneElement, useId, useEffect, useRef, useState, type ReactElement } from 'react'
import { ArrowUp, MessageSquarePlus, Square, X } from 'lucide-react'
import { AssistantResponseBlocks } from './AssistantResponseBlocks'
import { WorkspaceActions } from './WorkspaceCard'
import { createDataProjectSession, getMessages, request, stopChat } from '@/lib/api'
import { collaborationApi, type CollaborationState, type SharedDraft, type Review, type WorkReference } from '@/lib/collaboration-api'
import { extractResponseBlocks } from '@/lib/responseBlocks'
import { useSSE } from '@/lib/useSSE'
import { getDesktopBridge } from '@/lib/desktopBridge'
import { workspaceApi } from '@/lib/workspace-api'
import type { AssistantResponseBlock, Session, WorkspaceRefBlock } from '@/types'
import styles from './ProjectCollaboration.module.css'

type ChatItem = { role: string; content: string; blocks: AssistantResponseBlock[] }
const problemText = (error: unknown) => error instanceof Error ? error.message : '操作未完成，请重试'

export function ProjectCollaboration({ projectId, source, sessions, onDirtyChange, onProfessional }: {
  projectId: string; source: string; sessions: Session[]; onDirtyChange: (dirty: boolean) => void; onProfessional: () => void
}) {
  const [session, setSession] = useState('')
  const [state, setState] = useState<CollaborationState | null>(null)
  const [messages, setMessages] = useState<ChatItem[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [draft, setDraft] = useState<SharedDraft | null>(null)
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [advancedDirty, setAdvancedDirty] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [focus, setFocus] = useState<WorkReference | undefined>()
  const abort = useRef<AbortController | null>(null)
  const sending = useRef(false)
  const draftRef = useRef(draft)
  const dirtyRef = useRef(dirty)
  const bottom = useRef<HTMLDivElement>(null)
  const { send } = useSSE()
  const api = (id = session) => collaborationApi(projectId, id)

  function update(value: SharedDraft) { draftRef.current = value; dirtyRef.current = true; setDraft(value); setDirty(true); setConfirm(false) }
  async function load(id: string) {
    const next = await api(id).state()
    const history = await getMessages(id)
    setState(next)
    const turnIds = new Set(next.turns.map(t => t.id))
    const earlier = history.messages.filter(m => !turnIds.has(String(m.metadata?.collaboration_turn_id ?? '')))
    const current = [...next.turns].reverse().flatMap(t => t.output ? [
      { role: 'user', content: t.input.query, blocks: [] },
      { role: 'assistant', content: t.output.response, blocks: t.output.response_blocks },
    ] : [])
    setMessages([...earlier.map(m => ({ role: m.role, content: m.content, blocks: extractResponseBlocks(m) })), ...current])
    return next
  }
  useEffect(() => { onDirtyChange(dirty || advancedDirty) }, [dirty, advancedDirty, onDirtyChange])
  useEffect(() => { getDesktopBridge()?.setTaskRunning(busy) }, [busy])
  useEffect(() => getDesktopBridge()?.onPrepareQuit?.(async () => {
    abort.current?.abort()
    if (session) await stopChat(session).catch(() => undefined)
  }), [session])
  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => { if (dirty || advancedDirty) { event.preventDefault(); event.returnValue = '' } }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty, advancedDirty])
  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    const id = params.get('conversation')
    if (id) void select(id, params.get('draft') ?? undefined)
    return () => { abort.current?.abort() }
    // A project switch mounts a fresh collaboration surface.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId])
  useEffect(() => { bottom.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }) }, [messages, status])

  async function select(id: string, draftId?: string) {
    if (advancedDirty) { setError('先应用或还原高级字段，再切换对话。'); return }
    if (dirtyRef.current) { setError('先同步当前草稿，再切换对话。'); return }
    setLoading(true); setError(''); setSession(id); setDraft(null); draftRef.current = null; setFocus(undefined)
    try {
      const next = id ? await load(id) : null
      if (!id) { setState(null); setMessages([]) }
      const selected = next?.drafts.find(d => d.id === draftId && d.status === 'editing')
      if (selected) { setDraft(selected); draftRef.current = selected; setFocus({ kind: 'draft', id: selected.id, revision: selected.revision }) }
      const url = new URL(window.location.href)
      if (id) url.searchParams.set('conversation', id); else url.searchParams.delete('conversation')
      url.searchParams.delete('draft'); window.history.replaceState(null, '', url)
    } catch (error) { setError(problemText(error)) }
    finally { setLoading(false) }
  }

  async function flush() {
    if (advancedDirty) throw new Error('高级字段尚未应用。请先点击“应用高级字段”或还原，再继续。')
    if (!draftRef.current || !dirtyRef.current) return draftRef.current
    setSaving(true)
    try {
      const saved = await api().save(draftRef.current)
      draftRef.current = saved; dirtyRef.current = false; setDraft(saved); setDirty(false)
      setFocus({ kind: 'draft', id: saved.id, revision: saved.revision })
      return saved
    } finally { setSaving(false) }
  }

  async function open(block: WorkspaceRefBlock) {
    setError(''); setLoading(true)
    try {
      await flush()
      setDraft(null)
      const next = await api().state()
      setState(next)
      let selected = next.drafts.find(d => d.id === block.draft_id)
      if (!selected || selected.status !== 'editing') {
        const path = ({ query: 'queries', chart: 'charts', dashboard: 'dashboards' })[block.kind]
        const asset = await request<{ id: string; revision: number; definition: Record<string, unknown> }>(`/api/data-projects/${projectId}/workspace/${path}/${selected?.base?.id ?? block.id}`)
        const parameters = selected?.parameters ?? {}
        selected = await api().create(block.kind, asset.definition, { kind: block.kind, id: asset.id, revision: asset.revision }, parameters)
      }
      setDraft(selected); draftRef.current = selected; setConfirm(false)
      setFocus({ kind: 'draft', id: selected.id, revision: selected.revision })
    } catch (error) { setDraft(draftRef.current); setError(problemText(error)) }
    finally { setLoading(false) }
  }

  async function submit(reviewAction?: Review['action']) {
    if (sending.current || busy || saving || loading || (!input.trim() && !reviewAction)) return
    sending.current = true
    setLoading(true)
    setError('')
    const text = reviewAction ? ({ apply: '保存这份已审阅的草稿', run: '按当前草稿运行查询', reject: '拒绝这份草稿' })[reviewAction] : input.trim()
    let id = session
    try {
      const saved = await flush()
      if (!id) {
        id = (await createDataProjectSession(projectId, text.slice(0, 36))).session_id
        setSession(id)
        const url = new URL(window.location.href); url.searchParams.set('conversation', id); window.history.replaceState(null, '', url)
      }
      const latest = await api(id).state()
      // Do not silently adopt a remote conversation change after an unsent prompt.
      if (state && latest.revision !== state.revision) { setState(latest); throw new Error('另一窗口已推进对话。输入已保留，请重新审阅后发送。') }
      const review: Review | undefined = reviewAction && saved ? { draft_id: saved.id, revision: saved.revision, action: reviewAction, confirm_semantics: confirm } : undefined
      const currentFocus = saved ? { kind: 'draft' as const, id: saved.id, revision: saved.revision } : focus
      setBusy(true); setStatus('准备协作…')
      setLoading(false)
      const controller = new AbortController(); abort.current = controller
      const pending: ChatItem = { role: 'assistant', content: '', blocks: [] }
      setMessages(current => [...current, { role: 'user', content: text, blocks: [] }, pending])
      let failed = false
      const sessionId = id
      send(id, text, {
        onMessage(event) {
          if (event.event === 'status') setStatus(event.data.message)
          if (event.event === 'token') { pending.content += event.data.content; setMessages(current => [...current.slice(0, -1), { ...pending }]) }
          if (event.event === 'response_blocks') { pending.blocks = extractResponseBlocks(event.data); setMessages(current => [...current.slice(0, -1), { ...pending }]) }
          if (event.event === 'error') { failed = true; setError(event.data.message) }
        },
        onError(message) { failed = true; sending.current = false; setError(message); setBusy(false); setStatus('') },
        onDone() {
          sending.current = false; setBusy(false); setLoading(true); setStatus('')
          if (!failed && !reviewAction) setInput('')
          void load(sessionId).then(next => {
            if (review && !dirtyRef.current) { setDraft(null); draftRef.current = null; setFocus(next.state.focus) }
          }).catch(error => setError(`成果可从对话恢复：${problemText(error)}`)).finally(() => setLoading(false))
        },
      }, controller.signal, 'fast', 'auto', { request_key: crypto.randomUUID(), expected_revision: latest.revision, focus: currentFocus, review })
    } catch (error) { sending.current = false; setLoading(false); setError(problemText(error)) }
  }

  return <WorkspaceActions.Provider value={block => void open(block)}><div className={styles.workspace}>
    <main className={styles.conversation}>
      <div className={styles.toolbar}><span className={styles.source}>来源 · {source}</span><div className="flex min-w-0 flex-wrap items-center gap-2">
        <select aria-label="选择协作对话" value={session} disabled={busy || loading || saving} onChange={e => void select(e.target.value)}><option value="">新对话</option>{session && !sessions.some(s => s.id === session) && <option value={session}>当前对话</option>}{sessions.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
        <button aria-label="新对话" disabled={busy || saving} onClick={() => void select('')}><MessageSquarePlus size={17} /></button><button onClick={onProfessional} disabled={busy}>专业工作台</button></div></div>
      <div className={styles.messages} aria-busy={busy || loading}>
        {!messages.length && !loading && <div className={styles.empty}><p className={styles.eyebrow}>一起完成分析</p><h2>先说你要解决的问题</h2><p>AI 准备查询和图表，你随时查看依据、修改口径，再继续推进。</p><div className={styles.suggestions}>{['先看看数据里有哪些可分析的内容', '比较不同渠道的收入，先只返回表格'].map(text => <button key={text} onClick={() => setInput(text)}>{text}</button>)}</div></div>}
        {messages.map((message, i) => <article key={i} className={message.role === 'user' ? styles.user : styles.assistant} aria-label={message.role === 'user' ? '你的消息' : 'AI 回复'}>{message.role === 'user' ? message.content : message.blocks.length ? <AssistantResponseBlocks blocks={message.blocks} /> : <p className="whitespace-pre-wrap">{message.content}</p>}</article>)}
        <div ref={bottom} />
      </div>
      {state?.turns.some(t => t.output && t.delivery !== 'delivered') && <p role="status" className={styles.notice}>成果已保存，聊天记录待恢复。<button onClick={() => void load(session).catch(e => setError(problemText(e)))}>重新加载</button></p>}
      {error && <div role="alert" className={styles.error}>{error}<button onClick={() => { if (session) void load(session).catch(e => setError(problemText(e))) }}>重新加载状态</button><span>未同步的草稿与输入会保留。</span></div>}
      <form className={styles.composer} onSubmit={event => { event.preventDefault(); void submit() }}><label htmlFor="collaboration-message" className="sr-only">分析目标或后续要求</label><textarea id="collaboration-message" value={input} onChange={event => setInput(event.target.value)} placeholder={focus ? '基于当前成果继续，例如：改成折线图…' : '描述分析目标，或提出一个问题…'} rows={3} />
        <div><span aria-live="polite">{status || (dirty ? '发送前会先同步草稿' : draft ? `当前 ${draft.kind} 草稿 · v${draft.revision}` : 'AI 准备，人来审阅')}</span>{busy ? <button type="button" onClick={() => void stopChat(session).catch(e => setError(problemText(e)))}><Square size={15} />停止</button> : <button type="submit" disabled={!input.trim() || saving || loading}><ArrowUp size={17} />发送</button>}</div></form>
    </main>
    {draft && <aside className={styles.editor} aria-label="专业编辑面板"><header><div><span className={styles.eyebrow}>共享草稿 · v{draft.revision}</span><h2>审阅与修改</h2></div><button aria-label="收起编辑面板" disabled={saving} onClick={() => { if (dirty || advancedDirty) { setError('先同步草稿，再收起编辑器。'); return } setDraft(null); draftRef.current = null }}><X size={18} /></button></header>
      <fieldset disabled={saving || loading} className={styles.fields}>
        <Field label="名称"><input value={String(draft.definition.name ?? '')} onChange={e => update({ ...draft, definition: { ...draft.definition, name: e.target.value } })} /></Field>
        {draft.kind === 'query' && <><Field label="分析目标"><textarea value={String(draft.definition.objective ?? '')} onChange={e => update({ ...draft, definition: { ...draft.definition, objective: e.target.value } })} /></Field><Field label="口径说明"><textarea value={String(draft.definition.summary ?? '')} onChange={e => update({ ...draft, definition: { ...draft.definition, summary: e.target.value } })} /></Field><Field label="SQL · 只读"><textarea className={styles.sql} value={String(draft.definition.sql ?? '')} onChange={e => update({ ...draft, definition: { ...draft.definition, sql: e.target.value, author: 'analyst' } })} /></Field>
          {((draft.definition.parameters ?? []) as { name: string; label: string; kind: string; choices?: string[] }[]).map(p => <Field label={p.label} key={p.name}>{p.kind === 'enum' ? <select value={String(draft.parameters[p.name] ?? '')} onChange={e => update({ ...draft, parameters: { ...draft.parameters, [p.name]: e.target.value } })}>{p.choices?.map(c => <option key={c}>{c}</option>)}</select> : <input type={p.kind === 'date' ? 'date' : 'number'} value={String(draft.parameters[p.name] ?? '')} onChange={e => update({ ...draft, parameters: { ...draft.parameters, [p.name]: p.kind === 'number' ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value } })} />}</Field>)}
          <label className={styles.check}><input type="checkbox" checked={confirm} onChange={e => setConfirm(e.target.checked)} />我已核对业务口径与假设</label></>}
        {draft.kind === 'chart' && <ChartFields draft={draft} update={update} />}
        {draft.kind === 'dashboard' && <DashboardFields projectId={projectId} draft={draft} update={update} />}
        <details><summary>高级字段与假设</summary><JsonFields key={draft.id} onPending={setAdvancedDirty} value={draft.definition} onChange={definition => update({ ...draftRef.current!, definition })} /></details>
      </fieldset>
      <footer><button disabled={saving || (!dirty && !advancedDirty)} onClick={() => void flush().catch(e => setError(problemText(e)))}>{saving ? '同步中…' : dirty || advancedDirty ? '同步草稿' : '草稿已同步'}</button><button disabled={busy || saving} onClick={() => void submit(draft.kind === 'query' ? 'run' : 'apply')}>{draft.kind === 'query' ? '保存并运行' : '审阅并保存'}</button><button disabled={busy || saving} onClick={() => void submit('reject')}>拒绝</button></footer>
    </aside>}
  </div></WorkspaceActions.Provider>
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  const id = useId()
  return <div className={styles.field}><label htmlFor={id}>{label}</label>{cloneElement(children as ReactElement<{ id: string }>, { id })}</div>
}
function ChartFields({ draft, update }: { draft: SharedDraft; update: (draft: SharedDraft) => void }) {
  const spec = draft.definition.spec as Record<string, unknown>
  const change = (key: string, value: unknown) => update({ ...draft, definition: { ...draft.definition, spec: { ...spec, [key]: value } } })
  return <><Field label="图表类型"><select value={String(spec.kind)} onChange={e => change('kind', e.target.value)}><option value="table">表格</option><option value="bar">柱状图</option><option value="line">折线图</option></select></Field>{spec.kind !== 'table' && <><Field label="维度字段"><input value={String(spec.x ?? '')} onChange={e => change('x', e.target.value)} /></Field><Field label="数值字段"><input value={String(spec.y ?? '')} onChange={e => change('y', e.target.value)} /></Field><Field label="颜色"><input type="color" value={String(spec.color ?? '#3b82f6')} onChange={e => change('color', e.target.value)} /></Field><Field label="小数位数"><input type="number" min={0} max={8} value={Number(spec.decimals ?? 2)} onChange={e => change('decimals', Number(e.target.value))} /></Field></>}</>
}
function JsonFields({ value, onChange, onPending }: { value: Record<string, unknown>; onChange: (value: Record<string, unknown>) => void; onPending: (pending: boolean) => void }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2))
  const [error, setError] = useState('')
  const pending = useRef(false)
  useEffect(() => { if (!pending.current) setText(JSON.stringify(value, null, 2)) }, [value])
  return <><label className={styles.field}><span>定义 JSON</span><textarea className={styles.sql} value={text} onChange={e => { pending.current = true; setText(e.target.value); onPending(true); setError('高级字段需点击应用后才会同步。') }} /></label><button type="button" onClick={() => { try { const parsed = JSON.parse(text); if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new Error(); pending.current = false; onChange(parsed); onPending(false); setError('') } catch { setError('请输入有效的 JSON 对象') } }}>应用高级字段</button><button type="button" onClick={() => { pending.current = false; setText(JSON.stringify(value, null, 2)); onPending(false); setError('') }}>还原高级字段</button>{error && <p role="status" className="text-sm text-[var(--text-muted)]">{error}</p>}</>
}

function DashboardFields({ projectId, draft, update }: { projectId: string; draft: SharedDraft; update: (draft: SharedDraft) => void }) {
  type Card = { id: string; chart_id: string; chart_revision: number; span: number; parameter_mapping: Record<string, string> }
  const cards = draft.definition.cards as Card[]
  const parameters = (draft.definition.parameters ?? []) as { name: string; label: string }[]
  const [names, setNames] = useState<Record<string, string>>({})
  useEffect(() => {
    let active = true
    void Promise.all(cards.map(card => workspaceApi(projectId).chart(card.chart_id, card.chart_revision))).then(assets => {
      if (active) setNames(Object.fromEntries(assets.map(asset => [asset.id, asset.definition.name])))
    }).catch(() => undefined)
    return () => { active = false }
  }, [projectId, cards])
  const change = (next: Card[]) => update({ ...draft, definition: { ...draft.definition, cards: next } })
  return <><Field label="列数"><select value={Number(draft.definition.columns ?? 2)} onChange={e => update({ ...draft, definition: { ...draft.definition, columns: Number(e.target.value) } })}><option value={1}>单列</option><option value={2}>双列</option></select></Field>
    <Field label="看板说明"><textarea value={String(draft.definition.description ?? '')} onChange={e => update({ ...draft, definition: { ...draft.definition, description: e.target.value } })} /></Field>
    {cards.map((card, index) => <section key={card.id} className="space-y-3 rounded-lg border border-[var(--border)] p-3"><p className="text-sm font-medium">{names[card.chart_id] ?? `图表 ${index + 1}`} · v{card.chart_revision}</p><div className="flex gap-2"><button type="button" disabled={index === 0} onClick={() => { const next = [...cards]; [next[index - 1], next[index]] = [next[index], next[index - 1]]; change(next) }}>上移</button><button type="button" disabled={index === cards.length - 1} onClick={() => { const next = [...cards]; [next[index + 1], next[index]] = [next[index], next[index + 1]]; change(next) }}>下移</button></div>
      <Field label={`图表 ${index + 1} 宽度`}><select value={card.span} onChange={e => change(cards.map((c, i) => i === index ? { ...c, span: Number(e.target.value) } : c))}><option value={1}>单列</option><option value={2}>整行</option></select></Field>
      {Object.entries(card.parameter_mapping).map(([name, mapped]) => <Field key={name} label={`图表 ${index + 1} 参数 ${name}`}><select value={mapped} onChange={e => change(cards.map((c, i) => i === index ? { ...c, parameter_mapping: { ...c.parameter_mapping, [name]: e.target.value } } : c))}>{parameters.map(p => <option key={p.name} value={p.name}>{p.label} ({p.name})</option>)}</select></Field>)}
    </section>)}<p className="text-sm text-[var(--text-muted)]">保存固定版本的组合与映射。整批刷新会重新取数，在“数据与工具 → 协作看板”运行。</p></>
}
