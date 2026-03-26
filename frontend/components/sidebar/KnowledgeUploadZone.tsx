'use client'

import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRight, Database, Search } from 'lucide-react'
import {
  deleteKnowledgeDocument,
  getKnowledgeDocuments,
  uploadKnowledgeDocument,
  type KnowledgeUploadResponse,
} from '@/lib/api'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import type { KnowledgeDocumentInfo } from '@/types'

type UploadOp = 'idle' | 'dragging' | 'uploading' | 'error'

const ACCEPTED = '.txt,.md,.pdf,.docx'
const ACCEPTED_EXT = new Set(['.txt', '.md', '.pdf', '.docx'])
const PAGE_SIZE = 20

function getExt(name: string) {
  const m = name.match(/\.[^.]+$/)
  return m ? m[0].toLowerCase() : ''
}

function formatBytes(size: number) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(1)} MB`
}

function formatUpdatedAt(value: string) {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.getMonth() + 1}/${date.getDate()} ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`
}

export function KnowledgeUploadZone() {
  const [op, setOp] = useState<UploadOp>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [successInfo, setSuccessInfo] = useState<KnowledgeUploadResponse | null>(null)
  const [documents, setDocuments] = useState<KnowledgeDocumentInfo[]>([])
  const [totalChunks, setTotalChunks] = useState(0)
  const [totalDocuments, setTotalDocuments] = useState(0)
  const [hasMore, setHasMore] = useState(false)
  const [loadingDocs, setLoadingDocs] = useState(false)
  const [deletingName, setDeletingName] = useState<string | null>(null)
  const [isListOpen, setIsListOpen] = useState(false)
  const [query, setQuery] = useState('')
  const inputRef = useRef<HTMLInputElement>(null)
  const deferredQuery = useDeferredValue(query)

  const refreshDocuments = useCallback(async (options?: { append?: boolean; offset?: number; q?: string }) => {
    setLoadingDocs(true)
    try {
      const res = await getKnowledgeDocuments({
        q: options?.q ?? deferredQuery,
        offset: options?.offset ?? 0,
        limit: PAGE_SIZE,
      })
      setDocuments(prev => (options?.append ? [...prev, ...res.documents] : res.documents))
      setTotalChunks(res.total_chunks)
      setTotalDocuments(res.total_documents)
      setHasMore(res.has_more)
    } catch {
      // ignore
    } finally {
      setLoadingDocs(false)
    }
  }, [deferredQuery])

  useEffect(() => {
    refreshDocuments({ q: deferredQuery })
  }, [deferredQuery, refreshDocuments])

  const doUpload = useCallback(async (file: File) => {
    if (!ACCEPTED_EXT.has(getExt(file.name))) {
      setErrorMsg('仅支持 .txt / .md / .pdf / .docx')
      setOp('error')
      return
    }

    setOp('uploading')
    setErrorMsg(null)
    try {
      const res = await uploadKnowledgeDocument(file)
      setSuccessInfo(res)
      setIsListOpen(true)
      setOp('idle')
      await refreshDocuments({ q: deferredQuery })
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : '知识库上传失败，请重试')
      setOp('error')
    }
  }, [refreshDocuments])

  const handleDelete = async (filename: string) => {
    setDeletingName(filename)
    try {
      await deleteKnowledgeDocument(filename)
      setSuccessInfo(null)
      await refreshDocuments({ q: deferredQuery })
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : '删除失败，请重试')
      setOp('error')
    } finally {
      setDeletingName(null)
    }
  }

  const onDragOver = (e: React.DragEvent) => { e.preventDefault(); setOp('dragging') }
  const onDragLeave = () => setOp(prev => prev === 'dragging' ? 'idle' : prev)
  const onDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setOp('idle')
    const file = e.dataTransfer.files[0]
    if (file) void doUpload(file)
  }
  const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) void doUpload(file)
    e.target.value = ''
  }

  const docsLabel = useMemo(() => {
    if (loadingDocs) return '同步中...'
    if (totalDocuments === 0) return '暂无文档'
    return `${totalDocuments} 个文档`
  }, [loadingDocs, totalDocuments])

  const latestDoc = documents[0]

  return (
    <div className="flex flex-col gap-2">
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED}
        style={{ display: 'none' }}
        onChange={onInputChange}
      />

      <div
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        onClick={() => op !== 'uploading' && inputRef.current?.click()}
        role="button"
        aria-label="上传知识库文档"
        className="flex flex-col items-start gap-1.5 rounded-md px-3 py-4 transition-all duration-150"
        style={{
          border: `1.5px dashed ${op === 'dragging' ? 'var(--brand)' : 'var(--border)'}`,
          background: op === 'dragging' ? 'var(--brand-light)' : 'transparent',
          cursor: op === 'uploading' ? 'default' : 'pointer',
        }}
      >
        <div className="flex items-center gap-2">
          <span className="text-lg">{op === 'uploading' ? '⏳' : op === 'dragging' ? '📚' : '🧠'}</span>
          <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>
            {op === 'uploading' ? '正在入库知识文档...' : '添加知识库文档'}
          </span>
        </div>
        <span className="text-xs" style={{ color: 'var(--text-muted)' }}>
          拖拽或点击上传制度、流程、规范文档
        </span>
        <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
          .txt / .md / .pdf / .docx
        </span>
      </div>

      <div
        className="flex items-center justify-between rounded-md px-2.5 py-2"
        style={{ background: 'rgba(255,255,255,0.03)' }}
      >
        <div className="flex flex-col">
          <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>知识库概览</span>
          <span className="text-sm font-medium" style={{ color: 'var(--text)' }}>{docsLabel}</span>
        </div>
        <div className="text-right">
          <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>已索引块</div>
          <div className="text-sm font-semibold" style={{ color: 'var(--brand)' }}>{totalChunks}</div>
        </div>
      </div>

      {successInfo && (
        <div
          className="rounded-md px-2.5 py-2 text-xs"
          style={{ background: 'rgba(52,211,153,0.10)', border: '1px solid rgba(52,211,153,0.25)', color: 'var(--success)' }}
        >
          <div className="font-medium">已入库：{successInfo.filename}</div>
          <div className="mt-1" style={{ color: 'var(--text-muted)' }}>
            新增 {successInfo.chunks_added} 块
            {successInfo.replaced_chunks_removed > 0 ? `，替换旧块 ${successInfo.replaced_chunks_removed} 个` : ''}
          </div>
        </div>
      )}

      {op === 'error' && errorMsg && (
        <div
          className="rounded-md px-2.5 py-2 text-xs"
          style={{ background: 'rgba(248,113,113,0.08)', border: '1px solid var(--error)', color: 'var(--error)' }}
        >
          {errorMsg}
        </div>
      )}

      <Collapsible open={isListOpen} onOpenChange={setIsListOpen}>
        <div
          className="rounded-md border"
          style={{
            borderColor: 'var(--layer-border)',
            background: 'rgba(255,255,255,0.02)',
            overflow: 'hidden',
          }}
        >
          <CollapsibleTrigger asChild>
            <button
              className="flex w-full items-center gap-2 px-2.5 py-2.5 text-left transition-colors"
              style={{ color: 'var(--text)' }}
            >
              <ChevronRight
                size={14}
                style={{
                  color: 'var(--text-muted)',
                  transform: isListOpen ? 'rotate(90deg)' : 'rotate(0deg)',
                  transition: 'transform 0.18s ease',
                  flexShrink: 0,
                }}
              />
              <div className="min-w-0 flex-1">
                <div className="text-[12px] font-semibold">知识库文档概览</div>
              <div className="mt-0.5 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {totalDocuments === 0 && !loadingDocs
                    ? '还没有知识库文档'
                    : isListOpen
                    ? '收起文档列表'
                    : latestDoc
                    ? `最近更新：${latestDoc.filename}`
                    : docsLabel}
                </div>
              </div>
              <div className="text-right">
                <div className="text-[10px]" style={{ color: 'var(--text-muted)' }}>文档</div>
                <div className="text-[12px] font-semibold" style={{ color: 'var(--text-bright)' }}>{docsLabel}</div>
              </div>
            </button>
          </CollapsibleTrigger>

          {!isListOpen && latestDoc && documents.length > 0 && (
            <div
              className="mx-2.5 mb-2 flex items-center gap-2 rounded-md px-2 py-2"
              style={{ background: 'rgba(255,255,255,0.025)' }}
            >
              <Database size={14} style={{ color: 'var(--brand)', flexShrink: 0 }} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-[12px] font-medium" style={{ color: 'var(--text)' }}>
                  {latestDoc.filename}
                </div>
                <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  {formatBytes(latestDoc.size_bytes ?? 0)} · {formatUpdatedAt(latestDoc.updated_at)}
                </div>
              </div>
            </div>
          )}

          <CollapsibleContent>
            <div
              className="flex flex-col gap-2 border-t px-2.5 py-2"
              style={{
                borderColor: 'var(--layer-border)',
                maxHeight: '220px',
                overflow: 'hidden',
              }}
            >
              <label
                className="flex items-center gap-2 rounded-md px-2.5 py-2"
                style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid var(--layer-border)' }}
              >
                <Search size={14} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
                <input
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  placeholder="搜索文档名"
                  style={{
                    flex: 1,
                    minWidth: 0,
                    background: 'transparent',
                    border: 'none',
                    outline: 'none',
                    color: 'var(--text)',
                    fontSize: '12px',
                  }}
                />
              </label>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', color: 'var(--text-muted)', fontSize: '11px' }}>
                <span>{loadingDocs ? '同步中...' : `显示 ${documents.length} / ${totalDocuments}`}</span>
                {deferredQuery && <span>筛选：{deferredQuery}</span>}
              </div>

              <div
                className="flex flex-col gap-1"
                style={{
                  minHeight: 0,
                  overflowY: 'auto',
                }}
              >
                {documents.length === 0 && !loadingDocs ? (
                  <div className="rounded-md px-2.5 py-2 text-xs" style={{ color: 'var(--text-muted)' }}>
                    {deferredQuery ? '没有匹配的文档。' : '上传后，制度与流程类问题就能直接检索这些内容。'}
                  </div>
                ) : (
                  documents.map(doc => (
                    <div
                      key={doc.filename}
                      className="flex items-center gap-2 rounded-md px-2.5 py-2"
                      style={{ background: 'rgba(255,255,255,0.03)' }}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[12px] font-medium" style={{ color: 'var(--text)' }}>
                          {doc.filename}
                        </div>
                        <div className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
                          {formatBytes(doc.size_bytes ?? 0)} · {formatUpdatedAt(doc.updated_at)}
                        </div>
                      </div>
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => void handleDelete(doc.filename)}
                        disabled={deletingName === doc.filename}
                        className="h-7 px-2 text-[11px]"
                        style={{ color: 'var(--text-muted)' }}
                      >
                        {deletingName === doc.filename ? '...' : '删除'}
                      </Button>
                    </div>
                  ))
                )}
              </div>

              {hasMore && !deferredQuery && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void refreshDocuments({ append: true, offset: documents.length, q: deferredQuery })}
                  disabled={loadingDocs}
                  className="h-8 text-[12px]"
                  style={{ color: 'var(--text-muted)' }}
                >
                  {loadingDocs ? '加载中...' : '加载更多'}
                </Button>
              )}
            </div>
          </CollapsibleContent>
        </div>
      </Collapsible>
    </div>
  )
}
