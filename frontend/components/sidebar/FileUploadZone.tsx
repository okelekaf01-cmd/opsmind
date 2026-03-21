'use client'

import { useCallback, useRef, useState } from 'react'
import { uploadFile } from '@/lib/api'
import { useAppContext } from '@/lib/context'
import type { FileInfo } from '@/types'

type UploadOp = 'idle' | 'dragging' | 'uploading' | 'error'

const ACCEPTED = '.xlsx,.xls,.csv'
const ACCEPTED_EXT = new Set(['.xlsx', '.xls', '.csv'])

export function FileUploadZone() {
  const { state, dispatch } = useAppContext()
  const { activeSessionId, uploadedFile } = state

  const [op, setOp]           = useState<UploadOp>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  // 检查文件扩展名
  function getExt(name: string) {
    const m = name.match(/\.[^.]+$/)
    return m ? m[0].toLowerCase() : ''
  }

  const doUpload = useCallback(async (file: File) => {
    if (!activeSessionId) {
      setErrorMsg('请先新建或选择一个对话')
      setOp('error')
      return
    }
    if (!ACCEPTED_EXT.has(getExt(file.name))) {
      setErrorMsg('仅支持 .xlsx / .xls / .csv')
      setOp('error')
      return
    }

    setOp('uploading')
    setErrorMsg(null)

    try {
      const res = await uploadFile(file, activeSessionId)
      const info: FileInfo = {
        name:      res.filename,
        rows:      res.rows,
        columns:   res.columns,
        sessionId: activeSessionId,
      }
      dispatch({ type: 'SET_UPLOADED_FILE', file: info })
      setOp('idle')
    } catch (e) {
      setErrorMsg(e instanceof Error ? e.message : '上传失败，请重试')
      setOp('error')
    }
  }, [activeSessionId, dispatch])

  // 拖拽
  const onDragOver  = (e: React.DragEvent) => { e.preventDefault(); setOp('dragging') }
  const onDragLeave = () => setOp(prev => prev === 'dragging' ? 'idle' : prev)
  const onDrop      = (e: React.DragEvent) => {
    e.preventDefault()
    setOp('idle')
    const file = e.dataTransfer.files[0]
    if (file) doUpload(file)
  }

  // 点击选择
  const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) doUpload(file)
    e.target.value = ''   // 允许重复选同一文件
  }

  const handleReplace = () => {
    dispatch({ type: 'SET_UPLOADED_FILE', file: null })
    setOp('idle')
    setErrorMsg(null)
  }

  // ── 已上传：显示文件信息 ──────────────────────────────────────
  const hasFile = uploadedFile !== null && uploadedFile.sessionId === activeSessionId

  if (hasFile && uploadedFile) {
    return (
      <div style={{
        padding: '10px 12px',
        borderRadius: 'var(--radius)',
        background: 'var(--surface-high)',
        border: '1px solid var(--border)',
        display: 'flex',
        flexDirection: 'column',
        gap: '4px',
      }}>
        <div style={{
          display: 'flex',
          alignItems: 'center',
          gap: '6px',
        }}>
          <span style={{ fontSize: '16px' }}>📄</span>
          <span style={{
            flex: 1,
            fontSize: '13px',
            color: 'var(--text)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}>
            {uploadedFile.name}
          </span>
        </div>
        <div style={{
          fontSize: '12px',
          color: 'var(--text-muted)',
          paddingLeft: '22px',
        }}>
          {uploadedFile.rows.toLocaleString()} 行 × {uploadedFile.columns} 列
        </div>
        <button
          onClick={handleReplace}
          style={{
            marginTop: '4px',
            background: 'none',
            border: 'none',
            color: 'var(--text-muted)',
            cursor: 'pointer',
            fontSize: '12px',
            textAlign: 'left',
            paddingLeft: '22px',
            textDecoration: 'underline',
          }}
        >
          更换文件
        </button>
      </div>
    )
  }

  // ── 上传区域 ─────────────────────────────────────────────────
  const isDragging  = op === 'dragging'
  const isUploading = op === 'uploading'

  return (
    <div>
      <div
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
        onDrop={onDrop}
        onClick={() => !isUploading && inputRef.current?.click()}
        role="button"
        aria-label="上传数据文件"
        style={{
          padding: '16px 12px',
          borderRadius: 'var(--radius)',
          border: `1.5px dashed ${isDragging ? 'var(--brand)' : 'var(--border)'}`,
          background: isDragging ? 'var(--brand-light)' : 'var(--surface)',
          cursor: isUploading ? 'default' : 'pointer',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: '6px',
          transition: 'border-color 0.15s, background 0.15s',
        }}
      >
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPTED}
          style={{ display: 'none' }}
          onChange={onInputChange}
        />

        {isUploading ? (
          <>
            <span style={{ fontSize: '20px' }}>⏳</span>
            <span style={{ fontSize: '13px', color: 'var(--text-muted)' }}>上传中...</span>
          </>
        ) : (
          <>
            <span style={{ fontSize: '20px' }}>{isDragging ? '📂' : '📁'}</span>
            <span style={{ fontSize: '13px', color: 'var(--text)', fontWeight: 500 }}>
              {isDragging ? '松开以上传' : '拖拽文件到此处'}
            </span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              或点击选择 &nbsp;·&nbsp; .xlsx / .xls / .csv
            </span>
          </>
        )}
      </div>

      {/* 错误提示 */}
      {op === 'error' && errorMsg && (
        <div style={{
          marginTop: '6px',
          padding: '6px 10px',
          borderRadius: 'var(--radius)',
          background: 'rgba(248, 113, 113, 0.08)',
          border: '1px solid var(--error)',
          color: 'var(--error)',
          fontSize: '12px',
          display: 'flex',
          gap: '6px',
        }}>
          <span>⚠</span>
          <span>{errorMsg}</span>
        </div>
      )}
    </div>
  )
}
