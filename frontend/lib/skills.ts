/**
 * lib/skills.ts — Skill 类型定义与 API 封装
 *
 * Skill 使用 OpenAI function calling 兼容的 JSON Schema 格式定义参数。
 * getSkillArgs() 从 parameters 中派生前端 UI 所需的参数列表，
 * 无需维护单独的 arguments 字段。
 */
import { resolveApiUrl } from '@/lib/api'
import { getToken } from '@/lib/auth'

/** JSON Schema property 扩展字段（x-* 为标准扩展机制） */
export interface SkillParameterProp {
  type: string
  description: string
  'x-label'?: string
  'x-placeholder'?: string
  'x-clause-key'?: string
  'x-clause-template'?: string
}

/** OpenAI function calling 标准 parameters 格式 */
export interface SkillParameters {
  type: 'object'
  properties: Record<string, SkillParameterProp>
  required: string[]
}

/** 前端 SkillPicker 使用的 UI 参数定义（从 SkillParameters 派生） */
export interface SkillArgDef {
  name: string
  label: string
  placeholder: string
  required: boolean
}

export interface SkillDef {
  name: string
  display_name: string
  description: string
  icon: string
  category: string
  requires_file: boolean
  auto_trigger: boolean
  parameters: SkillParameters
  prompt_template: string
}

export interface SkillsResponse {
  skills: SkillDef[]
}

/**
 * 从 JSON Schema parameters 派生 UI 参数列表。
 * SkillPicker 调用此函数获取表单字段，无需 Skill 定义中维护独立的 arguments 字段。
 */
export function getSkillArgs(skill: SkillDef): SkillArgDef[] {
  const { properties, required } = skill.parameters
  return Object.entries(properties).map(([name, prop]) => ({
    name,
    label: prop['x-label'] ?? prop.description,
    placeholder: prop['x-placeholder'] ?? '',
    required: required.includes(name),
  }))
}

export async function fetchSkills(): Promise<SkillDef[]> {
  const res = await fetch(resolveApiUrl('/api/skills'), {
    headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
  })
  if (!res.ok) return []
  const data: SkillsResponse = await res.json()
  return data.skills ?? []
}

export async function renderSkillPrompt(
  skillName: string,
  args: Record<string, string>,
): Promise<string> {
  const res = await fetch(resolveApiUrl('/api/skills/render'), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
    },
    body: JSON.stringify({ skill_name: skillName, args }),
  })
  if (!res.ok) throw new Error('渲染 Skill prompt 失败')
  const data = await res.json()
  return data.prompt as string
}
