'use client'

import { useMemo, useState, type CSSProperties } from 'react'
import { CheckCircle2, Sparkles } from 'lucide-react'
import { updatePreprocessIssue } from '@/lib/api'
import { useUploadedFile } from '@/lib/context'
import { DataPreviewTable } from '@/components/ui/DataPreviewTable'
import type {
  PreprocessIssue,
  PreprocessIssueType,
  PreprocessingIssues,
} from '@/types'

const ISSUE_LABELS: Record<PreprocessIssueType, string> = {
  wide_table: '宽表格式',
  subtotal_rows: '合计/小计行',
  unit_in_colname: '列名含单位',
  multi_header: '多级表头',
  metadata_rows: '表头偏移',
  special_missing: '特殊缺失标记',
  transposed: '行列颠倒',
  duplicate_cols: '重复列名',
}

type IssueActionState =
  | 'idle'
  | 'submitting'
  | 'confirmed'
  | 'reverted'
  | 'applied'
  | 'dismissed'
  | 'error'

type IssueKind = 'ask' | 'inform'

interface PreprocessingAdvisorCardProps {
  issues: PreprocessingIssues
  sessionId?: string
}

interface NormalizedIssue {
  issueType?: PreprocessIssueType
  label: string
  userMessage: string
  confidence: number
  params: Record<string, unknown> | null
  details: string[]
}

function compactText(value?: string | null): string | null {
  const text = value?.trim()
  return text ? text : null
}

function normalizeIssue(issue: PreprocessIssue): NormalizedIssue {
  const issueType = issue.issue_type ?? issue.type
  const primaryMessage =
    compactText(issue.user_message)
    ?? compactText(issue.summary)
    ?? compactText(issue.suggestion_text)
    ?? '发现了一项可能影响分析结果的数据整理建议。'

  const details = Array.from(new Set(
    [
      compactText(issue.summary),
      compactText(issue.suggestion_text),
      compactText(issue.columns_explanation),
    ].filter((item): item is string => Boolean(item) && item !== primaryMessage),
  ))

  const rawConfidence =
    typeof issue.confidence === 'number'
      ? issue.confidence
      : typeof issue.llm_confidence === 'number'
      ? issue.llm_confidence
      : 0

  return {
    issueType,
    label: issueType ? ISSUE_LABELS[issueType] : '数据整理建议',
    userMessage: primaryMessage,
    confidence: Math.max(0, Math.min(1, rawConfidence)),
    params: issue.params ?? issue.fix_params ?? null,
    details,
  }
}

function createIssueKey(issue: PreprocessIssue, index: number) {
  const normalized = normalizeIssue(issue)
  return `${normalized.issueType ?? 'unknown'}:${normalized.userMessage}:${index}`
}

function formatParamValue(value: unknown): string | null {
  if (value == null) return null
  if (Array.isArray(value)) {
    if (value.length === 0) return '空'
    return value.slice(0, 3).map(item => String(item)).join('、')
  }
  if (typeof value === 'object') {
    const keys = Object.keys(value as Record<string, unknown>)
    return keys.length > 0 ? `${keys.length} 项配置` : '空对象'
  }
  if (typeof value === 'boolean') {
    return value ? '是' : '否'
  }
  return String(value)
}

function buildParamEntries(params: Record<string, unknown> | null) {
  if (!params) return []

  return Object.entries(params)
    .map(([key, value]) => ({
      key,
      value: formatParamValue(value),
    }))
    .filter((entry): entry is { key: string; value: string } => Boolean(entry.value))
}

function buildStateText(kind: IssueKind, actionState: IssueActionState) {
  if (actionState === 'confirmed') {
    return '已确认沿用，后续分析会继续按这项预处理执行。'
  }
  if (actionState === 'reverted') {
    return '已恢复原样，后续分析不会继续沿用这项处理。'
  }
  if (actionState === 'applied') {
    return '已加入这项处理，后续分析会使用新的预处理方式。'
  }
  if (actionState === 'dismissed') {
    return '这项建议先不应用；如果后面需要，再重新考虑即可。'
  }
  if (actionState === 'error') {
    return '提交失败了，请稍后重试。'
  }
  if (kind === 'ask') {
    return '这项处理已经参与了本轮试算。确认后，以后的分析会继续沿用它。'
  }
  return '这是一项可选优化，只有你点击应用时才会写入后续分析流程。'
}

function ConfidencePill({
  confidence,
  kind,
}: {
  confidence: number
  kind: 'auto' | IssueKind
}) {
  const prefix = kind === 'auto' ? '已自动采用' : '建议可信度'

  return (
    <span
      style={{
        padding: '5px 10px',
        borderRadius: '999px',
        border: '1px solid var(--input-border)',
        background: 'rgba(255,255,255,0.03)',
        color: 'var(--text-muted)',
        fontSize: '12px',
        whiteSpace: 'nowrap',
      }}
    >
      {prefix} {Math.round(confidence * 100)}%
    </span>
  )
}

function CountPill({
  label,
  tone,
}: {
  label: string
  tone: 'brand' | 'success' | 'warning' | 'muted'
}) {
  const palette =
    tone === 'success'
      ? {
          color: 'var(--success)',
          border: 'rgba(52,211,153,0.22)',
          background: 'rgba(52,211,153,0.08)',
        }
      : tone === 'warning'
      ? {
          color: 'var(--warning)',
          border: 'rgba(251,191,36,0.22)',
          background: 'rgba(251,191,36,0.08)',
        }
      : tone === 'brand'
      ? {
          color: 'var(--brand)',
          border: 'color-mix(in srgb, var(--brand) 22%, transparent)',
          background: 'color-mix(in srgb, var(--brand) 8%, transparent)',
        }
      : {
          color: 'var(--text-muted)',
          border: 'var(--input-border)',
          background: 'rgba(255,255,255,0.03)',
        }

  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        padding: '5px 10px',
        borderRadius: '999px',
        border: `1px solid ${palette.border}`,
        background: palette.background,
        color: palette.color,
        fontSize: '12px',
        fontWeight: 600,
      }}
    >
      {label}
    </span>
  )
}

function ActionButton({
  label,
  onClick,
  disabled,
  tone = 'default',
}: {
  label: string
  onClick: () => void
  disabled?: boolean
  tone?: 'default' | 'primary' | 'danger'
}) {
  const toneStyle =
    tone === 'primary'
      ? {
          background: 'var(--brand)',
          color: '#fff',
          border: '1px solid color-mix(in srgb, var(--brand) 38%, transparent)',
        }
      : tone === 'danger'
      ? {
          background: 'rgba(248,113,113,0.08)',
          color: 'var(--error)',
          border: '1px solid rgba(248,113,113,0.22)',
        }
      : {
          background: 'rgba(255,255,255,0.03)',
          color: 'var(--text)',
          border: '1px solid var(--input-border)',
        }

  return (
    <button
      onClick={onClick}
      disabled={disabled}
      style={{
        padding: '10px 14px',
        borderRadius: '12px',
        cursor: disabled ? 'default' : 'pointer',
        fontSize: '13px',
        fontWeight: 600,
        opacity: disabled ? 0.6 : 1,
        transition: 'all 0.16s ease',
        ...toneStyle,
      }}
    >
      {label}
    </button>
  )
}

function IssueRow({
  issue,
  sessionId,
  kind,
  actionState,
  onConfirm,
  onRevert,
  onApply,
  onDismiss,
  onReset,
}: {
  issue: PreprocessIssue
  sessionId?: string
  kind: IssueKind
  actionState: IssueActionState
  onConfirm: () => void
  onRevert: () => void
  onApply: () => void
  onDismiss: () => void
  onReset: () => void
}) {
  const uploadedFile = useUploadedFile(sessionId ?? null)
  const preview = (uploadedFile?.preview as Record<string, unknown>[] | undefined) ?? []
  const normalized = useMemo(() => normalizeIssue(issue), [issue])
  const paramEntries = useMemo(() => buildParamEntries(normalized.params), [normalized.params])
  const [expanded, setExpanded] = useState(false)

  const disabled = !sessionId || !normalized.issueType || actionState === 'submitting'
  const isResolved =
    actionState === 'confirmed'
    || actionState === 'reverted'
    || actionState === 'applied'
    || actionState === 'dismissed'
  const hasDetails = normalized.details.length > 0 || paramEntries.length > 0 || preview.length > 0
  const stateText = buildStateText(kind, actionState)

  return (
    <div
      style={{
        border: '1px solid var(--layer-border)',
        borderRadius: '18px',
        padding: '16px',
        background: 'rgba(255,255,255,0.02)',
        display: 'flex',
        flexDirection: 'column',
        gap: '14px',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: '14px' }}>
        <div style={{ minWidth: 0, display: 'flex', flexDirection: 'column', gap: '6px' }}>
          <div style={{ color: 'var(--text-bright)', fontSize: '16px', fontWeight: 700 }}>
            {normalized.label}
          </div>
          <div style={{ color: 'var(--text)', fontSize: '15px', lineHeight: 1.6 }}>
            {normalized.userMessage}
          </div>
        </div>
        <ConfidencePill confidence={normalized.confidence} kind={kind} />
      </div>

      <div
        style={{
          borderRadius: '14px',
          background: 'color-mix(in srgb, var(--brand) 7%, transparent)',
          border: '1px solid color-mix(in srgb, var(--brand) 18%, transparent)',
          padding: '12px 14px',
          display: 'flex',
          flexDirection: 'column',
          gap: '6px',
        }}
      >
        <div style={{ color: 'var(--brand)', fontSize: '12px', fontWeight: 700, letterSpacing: '0.02em' }}>
          处理说明
        </div>
        <div style={{ color: actionState === 'error' ? 'var(--error)' : 'var(--text-muted)', fontSize: '13px', lineHeight: 1.7 }}>
          {stateText}
        </div>
      </div>

      {hasDetails && (
        <>
          <button
            onClick={() => setExpanded(prev => !prev)}
            style={{
              padding: 0,
              background: 'none',
              border: 'none',
              color: 'var(--brand)',
              fontSize: '13px',
              fontWeight: 600,
              textAlign: 'left',
              cursor: 'pointer',
              width: 'fit-content',
            }}
          >
            {expanded ? '收起上下文' : '查看上下文'}
          </button>

          {expanded && (
            <div style={detailPanelStyle}>
              {normalized.details.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  {normalized.details.map(detail => (
                    <div
                      key={detail}
                      style={{
                        color: 'var(--text)',
                        fontSize: '13px',
                        lineHeight: 1.7,
                      }}
                    >
                      {detail}
                    </div>
                  ))}
                </div>
              )}

              {paramEntries.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <div style={detailTitleStyle}>建议里携带的参数</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                    {paramEntries.slice(0, 8).map(entry => (
                      <span key={entry.key} style={paramChipStyle}>
                        {entry.key}: {entry.value}
                      </span>
                    ))}
                  </div>
                </div>
              )}

              {preview.length > 0 && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                  <div style={detailTitleStyle}>当前文件前 5 行预览</div>
                  <DataPreviewTable data={preview} />
                </div>
              )}
            </div>
          )}
        </>
      )}

      {isResolved ? (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: '12px',
            flexWrap: 'wrap',
            borderRadius: '14px',
            border: '1px solid var(--layer-border)',
            background: 'rgba(255,255,255,0.02)',
            padding: '12px 14px',
          }}
        >
          <div style={{ color: 'var(--text)', fontSize: '13px', lineHeight: 1.7 }}>
            {stateText}
          </div>
          <ActionButton label="重新考虑" onClick={onReset} disabled={!sessionId} />
        </div>
      ) : (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
          {kind === 'ask' ? (
            <>
              <ActionButton
                label={actionState === 'submitting' ? '提交中...' : '确认沿用'}
                onClick={onConfirm}
                disabled={disabled}
                tone="primary"
              />
              <ActionButton
                label="恢复原样"
                onClick={onRevert}
                disabled={disabled}
                tone="danger"
              />
            </>
          ) : (
            <>
              <ActionButton
                label={actionState === 'submitting' ? '提交中...' : '应用这项处理'}
                onClick={onApply}
                disabled={disabled}
                tone="primary"
              />
              <ActionButton
                label="暂时不处理"
                onClick={onDismiss}
                disabled={actionState === 'submitting'}
              />
            </>
          )}
        </div>
      )}
    </div>
  )
}

export function PreprocessingAdvisorCard({
  issues,
  sessionId,
}: PreprocessingAdvisorCardProps) {
  const [issueStates, setIssueStates] = useState<Record<string, IssueActionState>>({})

  const setState = (issueKey: string, value: IssueActionState) => {
    setIssueStates(prev => ({ ...prev, [issueKey]: value }))
  }

  const submitAction = async (
    issueKey: string,
    issue: PreprocessIssue,
    action: 'confirm' | 'revert' | 'apply',
    nextState: IssueActionState,
  ) => {
    const issueType = issue.issue_type ?? issue.type
    if (!sessionId || !issueType) return

    setState(issueKey, 'submitting')
    try {
      await updatePreprocessIssue(sessionId, issueType, action)
      setState(issueKey, nextState)
    } catch {
      setState(issueKey, 'error')
    }
  }

  const totalCount =
    issues.auto_applied.length +
    issues.ask_issues.length +
    issues.inform_issues.length

  if (totalCount === 0) {
    return null
  }

  return (
    <section
      style={{
        borderRadius: '20px',
        border: '1px solid var(--layer-border)',
        background: 'linear-gradient(180deg, rgba(255,255,255,0.03), rgba(255,255,255,0.015))',
        padding: '16px',
        display: 'flex',
        flexDirection: 'column',
        gap: '16px',
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px', color: 'var(--text-bright)' }}>
            <Sparkles size={16} />
            <span style={{ fontSize: '15px', fontWeight: 700 }}>
              发现了几处可能影响分析结果的数据格式问题
            </span>
          </div>
          <CountPill label={`共 ${totalCount} 项`} tone="brand" />
        </div>

        <div style={{ color: 'var(--text-muted)', fontSize: '13px', lineHeight: 1.7 }}>
          自动处理的我已经先处理掉了。其余建议只需要你判断结果是不是符合预期，不需要再理解底层参数。
        </div>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
          {issues.auto_applied.length > 0 && (
            <CountPill label={`自动采用 ${issues.auto_applied.length}`} tone="success" />
          )}
          {issues.ask_issues.length > 0 && (
            <CountPill label={`待确认 ${issues.ask_issues.length}`} tone="warning" />
          )}
          {issues.inform_issues.length > 0 && (
            <CountPill label={`可选优化 ${issues.inform_issues.length}`} tone="muted" />
          )}
        </div>
      </div>

      {issues.auto_applied.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div style={{ color: 'var(--success)', fontSize: '13px', fontWeight: 700 }}>
            已自动采用
          </div>
          {issues.auto_applied.map((issue, index) => {
            const normalized = normalizeIssue(issue)
            return (
              <div
                key={createIssueKey(issue, index)}
                style={{
                  borderRadius: '16px',
                  border: '1px solid rgba(52,211,153,0.18)',
                  background: 'rgba(52,211,153,0.08)',
                  padding: '12px 14px',
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '8px',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '10px' }}>
                  <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px', color: 'var(--text-bright)', fontSize: '14px', fontWeight: 600 }}>
                    <CheckCircle2 size={14} />
                    <span>{normalized.label}</span>
                  </div>
                  <ConfidencePill confidence={normalized.confidence} kind="auto" />
                </div>
                <div style={{ color: 'var(--text)', fontSize: '14px', lineHeight: 1.7 }}>
                  {normalized.userMessage}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {issues.ask_issues.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div style={{ color: 'var(--warning)', fontSize: '13px', fontWeight: 700 }}>
            请先确认这些建议
          </div>
          {issues.ask_issues.map((issue, index) => {
            const issueKey = createIssueKey(issue, index)
            const actionState = issueStates[issueKey] ?? 'idle'
            return (
              <IssueRow
                key={issueKey}
                issue={issue}
                sessionId={sessionId}
                kind="ask"
                actionState={actionState}
                onConfirm={() => submitAction(issueKey, issue, 'confirm', 'confirmed')}
                onRevert={() => submitAction(issueKey, issue, 'revert', 'reverted')}
                onApply={() => submitAction(issueKey, issue, 'confirm', 'confirmed')}
                onDismiss={() => setState(issueKey, 'dismissed')}
                onReset={() => setState(issueKey, 'idle')}
              />
            )
          })}
        </div>
      )}

      {issues.inform_issues.length > 0 && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '13px', fontWeight: 700 }}>
            这些优化是可选的
          </div>
          {issues.inform_issues.map((issue, index) => {
            const issueKey = createIssueKey(issue, index)
            const actionState = issueStates[issueKey] ?? 'idle'
            return (
              <IssueRow
                key={issueKey}
                issue={issue}
                sessionId={sessionId}
                kind="inform"
                actionState={actionState}
                onConfirm={() => submitAction(issueKey, issue, 'apply', 'applied')}
                onRevert={() => submitAction(issueKey, issue, 'revert', 'reverted')}
                onApply={() => submitAction(issueKey, issue, 'apply', 'applied')}
                onDismiss={() => setState(issueKey, 'dismissed')}
                onReset={() => setState(issueKey, 'idle')}
              />
            )
          })}
        </div>
      )}

      {!sessionId && (
        <div
          style={{
            borderRadius: '14px',
            border: '1px solid var(--input-border)',
            background: 'rgba(255,255,255,0.02)',
            padding: '12px 14px',
            color: 'var(--text-muted)',
            fontSize: '12px',
            lineHeight: 1.7,
          }}
        >
          当前没有可提交的会话上下文，所以这里只展示建议内容，不会把操作写回后端。
        </div>
      )}
    </section>
  )
}

const detailPanelStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.015)',
  padding: '12px',
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
}

const detailTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontSize: '12px',
  fontWeight: 700,
}

const paramChipStyle: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  padding: '6px 10px',
  borderRadius: '999px',
  border: '1px solid var(--input-border)',
  background: 'rgba(255,255,255,0.03)',
  color: 'var(--text)',
  fontSize: '12px',
}
