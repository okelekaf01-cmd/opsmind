'use client'

/**
 * SkillPicker — 嵌入 MessageInput 的「+」菜单中
 *
 * 行为：
 *   - 无参数 Skill：点击直接触发 onSend(renderedPrompt)
 *   - 有参数 Skill：点击展开参数表单，填写后点「开始分析」触发
 */

import { useEffect, useRef, useState, type CSSProperties } from 'react'
import {
  BarChart2,
  Stethoscope,
  ScanEye,
  SearchX,
  ChevronRight,
  Loader2,
} from 'lucide-react'
import type { SkillArgDef, SkillDef } from '@/lib/skills'
import { getSkillArgs, renderSkillPrompt } from '@/lib/skills'

interface SkillPickerProps {
  skills: SkillDef[]
  hasFile: boolean
  disabled: boolean
  onSend: (prompt: string) => void
  onClose: () => void
}

// lucide 图标映射
const ICON_MAP: Record<string, React.ReactNode> = {
  stethoscope:  <Stethoscope size={18} />,
  'scan-eye':   <ScanEye size={18} />,
  'bar-chart-2':<BarChart2 size={18} />,
  'search-x':   <SearchX size={18} />,
}

function SkillIcon({ name }: { name: string }) {
  return <>{ICON_MAP[name] ?? <ChevronRight size={18} />}</>
}

export function SkillPicker({ skills, hasFile, disabled, onSend, onClose }: SkillPickerProps) {
  const [activeSkill, setActiveSkill] = useState<SkillDef | null>(null)
  const [argValues, setArgValues]     = useState<Record<string, string>>({})
  const [loading, setLoading]         = useState(false)
  const [error, setError]             = useState<string | null>(null)
  const firstInputRef = useRef<HTMLInputElement>(null)

  // 展开表单时聚焦第一个输入框
  useEffect(() => {
    if (activeSkill && getSkillArgs(activeSkill).length > 0) {
      requestAnimationFrame(() => firstInputRef.current?.focus())
    }
  }, [activeSkill])

  const visibleSkills = skills.filter(s => !s.requires_file || hasFile)

  const handleSkillClick = async (skill: SkillDef) => {
    if (disabled) return
    if (getSkillArgs(skill).length === 0) {
      // 无参数，直接渲染并发送
      setLoading(true)
      try {
        const prompt = await renderSkillPrompt(skill.name, {})
        onSend(prompt)
        onClose()
      } catch {
        setError('获取分析模板失败，请重试')
      } finally {
        setLoading(false)
      }
    } else {
      // 有参数，展开表单
      setActiveSkill(skill)
      setArgValues({})
      setError(null)
    }
  }

  const handleSubmit = async () => {
    if (!activeSkill) return
    // 校验必填项
    const missing = getSkillArgs(activeSkill)
      .filter((a: SkillArgDef) => a.required && !argValues[a.name]?.trim())
      .map((a: SkillArgDef) => a.label)
    if (missing.length > 0) {
      setError(`请填写：${missing.join('、')}`)
      return
    }

    setLoading(true)
    setError(null)
    try {
      const prompt = await renderSkillPrompt(activeSkill.name, argValues)
      onSend(prompt)
      onClose()
    } catch {
      setError('生成分析模板失败，请重试')
    } finally {
      setLoading(false)
    }
  }

  const handleBack = () => {
    setActiveSkill(null)
    setArgValues({})
    setError(null)
  }

  // ── 参数表单视图 ────────────────────────────────────────────
  if (activeSkill) {
    return (
      <div style={panelStyle}>
        {/* 标题栏 */}
        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', marginBottom: '14px' }}>
          <button onClick={handleBack} style={backBtnStyle} title="返回">
            <ChevronRight size={14} style={{ transform: 'rotate(180deg)' }} />
          </button>
          <div style={{ color: 'var(--text-bright)', fontWeight: 600, fontSize: '14px' }}>
            {activeSkill.display_name}
          </div>
        </div>

        {/* 参数输入 */}
        <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          {getSkillArgs(activeSkill).map((arg: SkillArgDef, i: number) => (
            <div key={arg.name}>
              <label style={labelStyle}>
                {arg.label}
                {arg.required && <span style={{ color: 'var(--error)', marginLeft: '3px' }}>*</span>}
              </label>
              <input
                ref={i === 0 ? firstInputRef : undefined}
                value={argValues[arg.name] ?? ''}
                onChange={e => setArgValues(prev => ({ ...prev, [arg.name]: e.target.value }))}
                onKeyDown={e => e.key === 'Enter' && !e.shiftKey && handleSubmit()}
                placeholder={arg.placeholder}
                style={inputStyle}
              />
            </div>
          ))}
        </div>

        {error && (
          <div style={{ color: 'var(--error)', fontSize: '12px', marginTop: '8px' }}>
            {error}
          </div>
        )}

        <button
          onClick={handleSubmit}
          disabled={loading}
          style={submitBtnStyle(loading)}
        >
          {loading ? <Loader2 size={14} style={{ animation: 'spin 1s linear infinite' }} /> : null}
          {loading ? '生成中...' : '开始分析'}
        </button>
      </div>
    )
  }

  // ── 技能列表视图 ────────────────────────────────────────────
  const categories = [...new Set(visibleSkills.map(s => s.category))]

  return (
    <div style={panelStyle}>
      {categories.map(cat => (
        <div key={cat}>
          <div style={categoryLabelStyle}>{cat}</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
            {visibleSkills.filter(s => s.category === cat).map(skill => {
              const isDisabled = disabled || loading
              return (
                <button
                  key={skill.name}
                  onClick={() => handleSkillClick(skill)}
                  disabled={isDisabled}
                  title={skill.description}
                  style={skillItemStyle(isDisabled)}
                >
                  <div style={skillIconStyle}>
                    <SkillIcon name={skill.icon} />
                  </div>
                  <div style={{ flex: 1, textAlign: 'left', minWidth: 0 }}>
                    <div style={{ color: 'var(--text-bright)', fontSize: '14px', fontWeight: 600 }}>
                      {skill.display_name}
                    </div>
                    <div style={{ color: 'var(--text-muted)', fontSize: '12px', marginTop: '1px', lineHeight: 1.4 }}>
                      {skill.description}
                    </div>
                  </div>
                  {getSkillArgs(skill).length > 0 && (
                    <ChevronRight size={14} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
                  )}
                </button>
              )
            })}
          </div>
        </div>
      ))}

      {visibleSkills.length === 0 && (
        <div style={{ color: 'var(--text-muted)', fontSize: '13px', padding: '8px 4px', lineHeight: 1.6 }}>
          上传数据文件后，快捷分析功能将在这里出现。
        </div>
      )}

      {error && (
        <div style={{ color: 'var(--error)', fontSize: '12px', marginTop: '8px' }}>
          {error}
        </div>
      )}
    </div>
  )
}

// ── 样式常量 ───────────────────────────────────────────────────

const panelStyle: CSSProperties = {
  padding: '4px 0',
}

const categoryLabelStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '11px',
  fontWeight: 700,
  letterSpacing: '0.08em',
  textTransform: 'uppercase',
  padding: '8px 6px 6px',
}

const skillItemStyle = (disabled: boolean): CSSProperties => ({
  width: '100%',
  border: 'none',
  background: 'transparent',
  borderRadius: '12px',
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  padding: '9px 10px',
  cursor: disabled ? 'default' : 'pointer',
  opacity: disabled ? 0.48 : 1,
  transition: 'background 0.12s ease',
})

const skillIconStyle: CSSProperties = {
  width: '32px',
  height: '32px',
  borderRadius: '8px',
  background: 'color-mix(in srgb, var(--brand) 12%, transparent)',
  color: 'var(--brand)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flexShrink: 0,
}

const backBtnStyle: CSSProperties = {
  width: '24px',
  height: '24px',
  border: '1px solid var(--input-border)',
  borderRadius: '6px',
  background: 'transparent',
  color: 'var(--text-muted)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  cursor: 'pointer',
  flexShrink: 0,
}

const labelStyle: CSSProperties = {
  display: 'block',
  color: 'var(--text-muted)',
  fontSize: '12px',
  fontWeight: 600,
  marginBottom: '5px',
}

const inputStyle: CSSProperties = {
  width: '100%',
  boxSizing: 'border-box',
  background: 'var(--bg)',
  border: '1px solid var(--input-border)',
  borderRadius: '8px',
  padding: '8px 10px',
  color: 'var(--text-bright)',
  fontSize: '13px',
  outline: 'none',
}

const submitBtnStyle = (loading: boolean): CSSProperties => ({
  marginTop: '12px',
  width: '100%',
  padding: '10px',
  borderRadius: '10px',
  border: 'none',
  background: loading ? 'var(--surface-high)' : 'var(--brand)',
  color: loading ? 'var(--text-muted)' : '#fff',
  fontSize: '14px',
  fontWeight: 600,
  cursor: loading ? 'default' : 'pointer',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '6px',
  transition: 'background 0.15s ease',
})
