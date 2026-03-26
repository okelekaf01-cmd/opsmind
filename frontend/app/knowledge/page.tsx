'use client'

import { useEffect, useMemo, useState, type CSSProperties } from 'react'
import { BookOpenText, FolderTree, Layers3, PencilLine, Tags, Trash2 } from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import {
  deleteKnowledgeDocument,
  getKnowledgeCategories,
  getKnowledgeDocumentChunks,
  getKnowledgeDocuments,
  updateKnowledgeDocument,
  uploadKnowledgeDocument,
} from '@/lib/api'
import type { KnowledgeChunkInfo, KnowledgeDocumentInfo } from '@/types'

function parseTags(value: string): string[] {
  return value
    .split(',')
    .map(item => item.trim())
    .filter(Boolean)
}

export default function KnowledgePage() {
  const [documents, setDocuments] = useState<KnowledgeDocumentInfo[]>([])
  const [categories, setCategories] = useState<string[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [files, setFiles] = useState<FileList | null>(null)
  const [uploadCategory, setUploadCategory] = useState('')
  const [uploadTags, setUploadTags] = useState('')
  const [collectionType, setCollectionType] = useState<'enterprise' | 'system'>('enterprise')
  const [filterCategory, setFilterCategory] = useState('')
  const [filterStatus, setFilterStatus] = useState('')
  const [filterTag, setFilterTag] = useState('')
  const [selectedDoc, setSelectedDoc] = useState<KnowledgeDocumentInfo | null>(null)
  const [chunks, setChunks] = useState<KnowledgeChunkInfo[]>([])
  const [chunkLoading, setChunkLoading] = useState(false)
  const [editName, setEditName] = useState('')
  const [editCategory, setEditCategory] = useState('')
  const [editTags, setEditTags] = useState('')

  const refresh = async (nextSelectedId?: string | null) => {
    setLoading(true)
    setError(null)
    try {
      const [nextDocs, nextCategories] = await Promise.all([
        getKnowledgeDocuments({
          category: filterCategory || undefined,
          status: filterStatus || undefined,
          tag: filterTag || undefined,
          collectionType,
          limit: 100,
        }),
        getKnowledgeCategories(),
      ])
      setDocuments(nextDocs.documents)
      setCategories(nextCategories)

      const targetId = nextSelectedId ?? selectedDoc?.id
      if (targetId) {
        const matched = nextDocs.documents.find(document => document.id === targetId) ?? null
        setSelectedDoc(matched)
        if (matched) {
          setEditName(matched.display_name)
          setEditCategory(matched.category ?? '')
          setEditTags((matched.tags ?? []).join(', '))
        }
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '知识库加载失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void refresh()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterCategory, filterStatus, filterTag, collectionType])

  const selectedSummary = useMemo(() => {
    if (!selectedDoc) return '点击文档查看分块与元数据'
    return `${selectedDoc.chunk_count} 个分块 · ${selectedDoc.status}`
  }, [selectedDoc])

  const openDocument = async (document: KnowledgeDocumentInfo) => {
    setSelectedDoc(document)
    setEditName(document.display_name)
    setEditCategory(document.category ?? '')
    setEditTags((document.tags ?? []).join(', '))
    setChunkLoading(true)
    try {
      const nextChunks = await getKnowledgeDocumentChunks(document.id)
      setChunks(nextChunks)
    } catch {
      setChunks([])
    } finally {
      setChunkLoading(false)
    }
  }

  const handleUpload = async () => {
    if (!files || files.length === 0) return
    setUploading(true)
    setError(null)
    try {
      for (const file of Array.from(files)) {
        await uploadKnowledgeDocument(file, {
          category: uploadCategory || undefined,
          tags: parseTags(uploadTags),
          collection_type: collectionType,
        })
      }
      setFiles(null)
      setUploadCategory('')
      setUploadTags('')
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '上传失败')
    } finally {
      setUploading(false)
    }
  }

  const handleSave = async () => {
    if (!selectedDoc) return
    try {
      await updateKnowledgeDocument(selectedDoc.id, {
        display_name: editName,
        category: editCategory || null,
        tags: parseTags(editTags),
      })
      await refresh(selectedDoc.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    }
  }

  const handleDelete = async (document: KnowledgeDocumentInfo) => {
    try {
      await deleteKnowledgeDocument(document.id)
      if (selectedDoc?.id === document.id) {
        setSelectedDoc(null)
        setChunks([])
      }
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败')
    }
  }

  return (
    <AppShell>
      <div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 40px' }}>
        <div style={{ maxWidth: '1200px', margin: '0 auto', display: 'grid', gap: '22px' }}>
          <header style={{ display: 'grid', gap: '8px' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: '13px', letterSpacing: '0.12em' }}>
              KNOWLEDGE BASE
            </div>
            <h1 style={{ margin: 0, color: 'var(--text-bright)', fontSize: '34px', letterSpacing: '-0.04em' }}>
              企业知识库
            </h1>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px', lineHeight: 1.7 }}>
              上传、筛选、编辑并检查知识库文档分块质量。企业私有知识会优先于系统内置知识参与检索。
            </p>
          </header>

          <section style={cardStyle}>
            <div style={sectionHeaderStyle}>
              <div style={iconWrapStyle}><BookOpenText size={16} /></div>
              <div>
                <div style={sectionTitleStyle}>上传文档</div>
                <div style={sectionDescStyle}>支持一次选择多个文件，并为它们附加分类与标签。</div>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1.2fr 1fr 1fr 0.9fr', gap: '12px' }}>
              <input
                type="file"
                multiple
                accept=".txt,.md,.pdf,.docx"
                onChange={event => setFiles(event.target.files)}
                style={fieldStyle}
              />
              <input
                value={uploadCategory}
                onChange={event => setUploadCategory(event.target.value)}
                placeholder="分类，例如：制度"
                style={fieldStyle}
              />
              <input
                value={uploadTags}
                onChange={event => setUploadTags(event.target.value)}
                placeholder="标签，逗号分隔"
                style={fieldStyle}
              />
              <select
                value={collectionType}
                onChange={event => setCollectionType(event.target.value as 'enterprise' | 'system')}
                style={fieldStyle}
              >
                <option value="enterprise">企业私有</option>
                <option value="system">系统内置</option>
              </select>
            </div>

            <button
              onClick={handleUpload}
              disabled={uploading || !files || files.length === 0}
              style={primaryButtonStyle}
            >
              {uploading ? '上传中...' : '上传到知识库'}
            </button>
          </section>

          <div style={{ display: 'grid', gridTemplateColumns: '1.6fr 1fr', gap: '20px', alignItems: 'start' }}>
            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}><FolderTree size={16} /></div>
                <div>
                  <div style={sectionTitleStyle}>文档列表</div>
                  <div style={sectionDescStyle}>按分类、状态和标签筛选当前知识库文档。</div>
                </div>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: '12px' }}>
                <select value={filterCategory} onChange={event => setFilterCategory(event.target.value)} style={fieldStyle}>
                  <option value="">全部分类</option>
                  {categories.map(category => (
                    <option key={category} value={category}>{category}</option>
                  ))}
                </select>
                <select value={filterStatus} onChange={event => setFilterStatus(event.target.value)} style={fieldStyle}>
                  <option value="">全部状态</option>
                  <option value="processing">processing</option>
                  <option value="ready">ready</option>
                  <option value="failed">failed</option>
                </select>
                <input
                  value={filterTag}
                  onChange={event => setFilterTag(event.target.value)}
                  placeholder="按标签过滤"
                  style={fieldStyle}
                />
              </div>

              {error && <div style={errorStyle}>{error}</div>}

              <div style={{ display: 'grid', gap: '10px' }}>
                {loading ? (
                  <div style={mutedBoxStyle}>加载中...</div>
                ) : documents.length === 0 ? (
                  <div style={mutedBoxStyle}>当前筛选条件下没有文档。</div>
                ) : (
                  documents.map(document => (
                    <article
                      key={document.id}
                      style={{
                        borderRadius: '18px',
                        border: selectedDoc?.id === document.id
                          ? '1px solid color-mix(in srgb, var(--brand) 30%, transparent)'
                          : '1px solid var(--layer-border)',
                        background: selectedDoc?.id === document.id
                          ? 'color-mix(in srgb, var(--brand) 10%, transparent)'
                          : 'rgba(255,255,255,0.03)',
                        padding: '14px 16px',
                        display: 'grid',
                        gap: '10px',
                      }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: '12px' }}>
                        <div>
                          <div style={{ color: 'var(--text-bright)', fontWeight: 700 }}>{document.display_name}</div>
                          <div style={{ color: 'var(--text-muted)', fontSize: '12px', marginTop: '3px' }}>
                            {document.collection_type} · {document.chunk_count} 块 · {document.status}
                          </div>
                        </div>
                        <div style={{ display: 'flex', gap: '8px' }}>
                          <button onClick={() => void openDocument(document)} style={ghostButtonStyle}>查看</button>
                          <button onClick={() => void handleDelete(document)} style={dangerButtonStyle}>
                            <Trash2 size={14} />
                          </button>
                        </div>
                      </div>
                      <div style={{ color: 'var(--text-muted)', fontSize: '12px', display: 'flex', gap: '16px', flexWrap: 'wrap' }}>
                        <span>分类：{document.category || '未设置'}</span>
                        <span>标签：{document.tags.join('、') || '无'}</span>
                        <span>更新时间：{new Date(document.updated_at).toLocaleString('zh-CN')}</span>
                      </div>
                    </article>
                  ))
                )}
              </div>
            </section>

            <section style={cardStyle}>
              <div style={sectionHeaderStyle}>
                <div style={iconWrapStyle}><Layers3 size={16} /></div>
                <div>
                  <div style={sectionTitleStyle}>{selectedDoc?.display_name ?? '文档详情'}</div>
                  <div style={sectionDescStyle}>{selectedSummary}</div>
                </div>
              </div>

              {selectedDoc ? (
                <>
                  <label style={{ display: 'grid', gap: '6px' }}>
                    <span style={labelStyle}><PencilLine size={14} /> 显示名</span>
                    <input value={editName} onChange={event => setEditName(event.target.value)} style={fieldStyle} />
                  </label>
                  <label style={{ display: 'grid', gap: '6px' }}>
                    <span style={labelStyle}><FolderTree size={14} /> 分类</span>
                    <input value={editCategory} onChange={event => setEditCategory(event.target.value)} style={fieldStyle} />
                  </label>
                  <label style={{ display: 'grid', gap: '6px' }}>
                    <span style={labelStyle}><Tags size={14} /> 标签</span>
                    <input value={editTags} onChange={event => setEditTags(event.target.value)} style={fieldStyle} />
                  </label>
                  <button onClick={handleSave} style={primaryButtonStyle}>保存元数据</button>

                  <div style={{ display: 'grid', gap: '10px', maxHeight: '420px', overflowY: 'auto' }}>
                    {chunkLoading ? (
                      <div style={mutedBoxStyle}>正在加载分块...</div>
                    ) : chunks.length === 0 ? (
                      <div style={mutedBoxStyle}>暂无分块内容。</div>
                    ) : (
                      chunks.map(chunk => (
                        <article key={chunk.chunk_id} style={{ borderRadius: '16px', border: '1px solid var(--layer-border)', padding: '12px 14px' }}>
                          <div style={{ color: 'var(--text-bright)', fontSize: '12px', fontWeight: 700 }}>
                            Chunk #{chunk.chunk_index + 1}
                          </div>
                          <div style={{ color: 'var(--text-muted)', fontSize: '13px', lineHeight: 1.7, marginTop: '8px', whiteSpace: 'pre-wrap' }}>
                            {chunk.text}
                          </div>
                        </article>
                      ))
                    )}
                  </div>
                </>
              ) : (
                <div style={mutedBoxStyle}>从左侧列表选择文档后，这里会显示元数据编辑与分块预览。</div>
              )}
            </section>
          </div>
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

const sectionHeaderStyle: CSSProperties = {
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

const sectionTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontWeight: 700,
  fontSize: '16px',
}

const sectionDescStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
  marginTop: '2px',
}

const fieldStyle: CSSProperties = {
  width: '100%',
  borderRadius: '14px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text)',
  padding: '12px 14px',
}

const primaryButtonStyle: CSSProperties = {
  border: 'none',
  borderRadius: '14px',
  background: 'var(--brand)',
  color: 'white',
  padding: '12px 16px',
  fontWeight: 700,
  cursor: 'pointer',
}

const ghostButtonStyle: CSSProperties = {
  border: '1px solid var(--layer-border)',
  borderRadius: '12px',
  background: 'transparent',
  color: 'var(--text)',
  padding: '8px 10px',
  cursor: 'pointer',
}

const dangerButtonStyle: CSSProperties = {
  border: '1px solid rgba(248,113,113,0.28)',
  borderRadius: '12px',
  background: 'rgba(248,113,113,0.08)',
  color: 'var(--error)',
  padding: '8px 10px',
  cursor: 'pointer',
  display: 'grid',
  placeItems: 'center',
}

const mutedBoxStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px dashed var(--layer-border)',
  color: 'var(--text-muted)',
  padding: '18px 16px',
  textAlign: 'center',
}

const errorStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px solid rgba(248,113,113,0.28)',
  background: 'rgba(248,113,113,0.08)',
  color: 'var(--error)',
  padding: '12px 14px',
  fontSize: '13px',
}

const labelStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
}
