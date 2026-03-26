'use client'

import { useEffect, useMemo, useState, type CSSProperties, type ReactNode } from 'react'
import {
  BellRing,
  Blocks,
  Gauge,
  LayoutGrid,
  LogOut,
  Palette,
  ShieldCheck,
  SlidersHorizontal,
  UserRound,
} from 'lucide-react'
import { AppShell } from '@/components/layout/AppShell'
import {
  changePassword,
  getAdminSettings,
  getCurrentUser,
  getWorkbenchSettings,
  logout,
  updateAdminSettings,
  updateProfile,
  updateWorkbenchSettings,
} from '@/lib/api'
import { clearToken } from '@/lib/auth'
import type { AdminSettings, WorkbenchSettings } from '@/types'

type Scope = 'my' | 'workbench' | 'admin'
type MySection = 'profile' | 'security'
type WorkbenchSection = 'experience' | 'memory'
type AdminSection = 'platform' | 'governance'

function applyTheme(theme: 'dark' | 'light') {
  if (typeof window === 'undefined') return
  window.localStorage.setItem('opsmind-theme', theme)
  document.documentElement.classList.toggle('light', theme === 'light')
}

function persistWorkbenchLocalPreferences(settings: WorkbenchSettings) {
  if (typeof window === 'undefined') return
  window.localStorage.setItem('opsmind-default-report-format', settings.default_report_format)
  applyTheme(settings.theme)
}

export default function SettingsPage() {
  const [scope, setScope] = useState<Scope>('my')
  const [mySection, setMySection] = useState<MySection>('profile')
  const [workbenchSection, setWorkbenchSection] = useState<WorkbenchSection>('experience')
  const [adminSection, setAdminSection] = useState<AdminSection>('platform')

  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [isAdmin, setIsAdmin] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [workbench, setWorkbench] = useState<WorkbenchSettings | null>(null)
  const [adminSettings, setAdminSettings] = useState<AdminSettings | null>(null)

  const scopeMeta = useMemo(() => {
    const items: Array<{ key: Scope; label: string; desc: string; icon: typeof UserRound }> = [
      { key: 'my' as const, label: '我的设置', desc: '个人资料、登录安全与通知偏好', icon: UserRound },
      { key: 'workbench' as const, label: '工作台设置', desc: '默认首页、主题和上下文记忆行为', icon: LayoutGrid },
    ]
    if (isAdmin) {
      items.push({
        key: 'admin' as const,
        label: '管理设置',
        desc: '系统默认值、图表路径和治理策略',
        icon: SlidersHorizontal,
      })
    }
    return items
  }, [isAdmin])

  useEffect(() => {
    const refresh = async () => {
      setLoading(true)
      setError(null)
      try {
        const [user, nextWorkbench] = await Promise.all([
          getCurrentUser(),
          getWorkbenchSettings(),
        ])
        setDisplayName(user.display_name)
        setEmail(user.email)
        setIsAdmin(user.is_admin)
        setWorkbench(nextWorkbench)
        persistWorkbenchLocalPreferences(nextWorkbench)

        if (user.is_admin) {
          const nextAdminSettings = await getAdminSettings()
          setAdminSettings(nextAdminSettings)
        } else {
          setAdminSettings(null)
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : '加载设置失败')
      } finally {
        setLoading(false)
      }
    }
    void refresh()
  }, [])

  const handleProfileSave = async () => {
    setSaving(true)
    setError(null)
    setMessage(null)
    try {
      const user = await updateProfile(displayName)
      setDisplayName(user.display_name)
      setMessage('个人资料已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败')
    } finally {
      setSaving(false)
    }
  }

  const handlePasswordSave = async () => {
    setSaving(true)
    setError(null)
    setMessage(null)
    try {
      await changePassword(oldPassword, newPassword)
      setOldPassword('')
      setNewPassword('')
      setMessage('密码已更新')
    } catch (err) {
      setError(err instanceof Error ? err.message : '修改密码失败')
    } finally {
      setSaving(false)
    }
  }

  const handleWorkbenchSave = async () => {
    if (!workbench) return
    setSaving(true)
    setError(null)
    setMessage(null)
    try {
      const next = await updateWorkbenchSettings(workbench)
      setWorkbench(next)
      persistWorkbenchLocalPreferences(next)
      setMessage('工作台设置已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存工作台设置失败')
    } finally {
      setSaving(false)
    }
  }

  const handleAdminSave = async () => {
    if (!adminSettings) return
    setSaving(true)
    setError(null)
    setMessage(null)
    try {
      const next = await updateAdminSettings(adminSettings)
      setAdminSettings(next)
      setMessage('管理设置已保存')
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存管理设置失败')
    } finally {
      setSaving(false)
    }
  }

  const handleLogout = async () => {
    try {
      await logout()
    } catch {
      // ignore
    } finally {
      clearToken()
      window.location.href = '/login'
    }
  }

  const renderMySettings = () => (
    <>
      <SectionTabs
        value={mySection}
        onChange={value => setMySection(value as MySection)}
        items={[
          { key: 'profile', label: '个人资料', icon: UserRound },
          { key: 'security', label: '密码与登录', icon: ShieldCheck },
        ]}
      />

      {mySection === 'profile' ? (
        <section style={cardStyle}>
          <SectionHeader
            icon={<UserRound size={16} />}
            title="个人资料"
            description="修改你在 OpsMind 中显示给他人的名字，邮箱保持只读。"
          />
          <label style={stackFieldStyle}>
            <span style={labelStyle}>邮箱</span>
            <input value={email} readOnly style={{ ...fieldStyle, opacity: 0.72 }} />
          </label>
          <label style={stackFieldStyle}>
            <span style={labelStyle}>显示名</span>
            <input value={displayName} onChange={event => setDisplayName(event.target.value)} style={fieldStyle} />
          </label>
          <div style={metaTextStyle}>当前身份：{isAdmin ? '管理员' : '普通用户'}</div>
          <button onClick={handleProfileSave} disabled={saving} style={primaryButtonStyle}>
            {saving ? '保存中...' : '保存个人资料'}
          </button>
        </section>
      ) : (
        <section style={cardStyle}>
          <SectionHeader
            icon={<ShieldCheck size={16} />}
            title="密码与登录"
            description="修改登录密码，并在需要时退出当前账号。"
          />
          <label style={stackFieldStyle}>
            <span style={labelStyle}>旧密码</span>
            <input type="password" value={oldPassword} onChange={event => setOldPassword(event.target.value)} style={fieldStyle} />
          </label>
          <label style={stackFieldStyle}>
            <span style={labelStyle}>新密码</span>
            <input type="password" value={newPassword} onChange={event => setNewPassword(event.target.value)} style={fieldStyle} />
          </label>
          <button onClick={handlePasswordSave} disabled={saving || !oldPassword || !newPassword} style={primaryButtonStyle}>
            {saving ? '提交中...' : '更新密码'}
          </button>
          <div style={dividerStyle} />
          <button onClick={handleLogout} style={dangerButtonStyle}>
            <LogOut size={16} />
            退出登录
          </button>
        </section>
      )}
    </>
  )

  const renderWorkbenchSettings = () => {
    if (!workbench) return <div style={mutedBoxStyle}>加载工作台设置中...</div>

    return (
      <>
        <SectionTabs
          value={workbenchSection}
          onChange={value => setWorkbenchSection(value as WorkbenchSection)}
          items={[
            { key: 'experience', label: '体验与默认值', icon: Palette },
            { key: 'memory', label: '记忆与压缩', icon: Blocks },
          ]}
        />

        {workbenchSection === 'experience' ? (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Palette size={16} />}
              title="体验与默认值"
              description="这些设置会影响你进入工作台后的默认体验。"
            />
            <InlineField label="主题">
              <select
                value={workbench.theme}
                onChange={event => setWorkbench(prev => prev ? { ...prev, theme: event.target.value as WorkbenchSettings['theme'] } : prev)}
                style={fieldStyle}
              >
                <option value="dark">暗色</option>
                <option value="light">浅色</option>
              </select>
            </InlineField>
            <InlineField label="默认首页">
              <select
                value={workbench.default_home}
                onChange={event => setWorkbench(prev => prev ? { ...prev, default_home: event.target.value as WorkbenchSettings['default_home'] } : prev)}
                style={fieldStyle}
              >
                <option value="chat">聊天工作台</option>
                <option value="data-sources">数据源</option>
                <option value="knowledge">知识库</option>
                <option value="settings">设置</option>
              </select>
            </InlineField>
            <InlineField label="默认报告格式">
              <select
                value={workbench.default_report_format}
                onChange={event => setWorkbench(prev => prev ? { ...prev, default_report_format: event.target.value as WorkbenchSettings['default_report_format'] } : prev)}
                style={fieldStyle}
              >
                <option value="md">Markdown</option>
                <option value="pdf">PDF</option>
              </select>
            </InlineField>
            <InlineField label="通知">
              <div style={hintBoxStyle}>
                当前版本默认使用页面内反馈，邮件与站内通知将在后续迭代接入。
              </div>
            </InlineField>
            <button onClick={handleWorkbenchSave} disabled={saving} style={primaryButtonStyle}>
              {saving ? '保存中...' : '保存工作台设置'}
            </button>
          </section>
        ) : (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Blocks size={16} />}
              title="记忆与压缩"
              description="控制自动上下文压缩什么时候触发，以及摘要保留多少最近消息。"
            />
            <ToggleRow
              label="启用自动上下文压缩"
              description="当会话变长时自动生成摘要，减少后续模型上下文长度。"
              checked={workbench.context_auto_compress_enabled}
              onChange={checked => setWorkbench(prev => prev ? { ...prev, context_auto_compress_enabled: checked } : prev)}
            />
            <InlineField label="自动压缩阈值">
              <input
                type="number"
                min={8}
                max={200}
                value={workbench.context_auto_compress_threshold}
                onChange={event => setWorkbench(prev => prev ? { ...prev, context_auto_compress_threshold: Number(event.target.value) || 24 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="摘要刷新间隔">
              <input
                type="number"
                min={1}
                max={100}
                value={workbench.context_summary_refresh_interval}
                onChange={event => setWorkbench(prev => prev ? { ...prev, context_summary_refresh_interval: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="摘要模式下保留最近消息数">
              <input
                type="number"
                min={1}
                max={50}
                value={workbench.recent_messages_with_summary}
                onChange={event => setWorkbench(prev => prev ? { ...prev, recent_messages_with_summary: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <button onClick={handleWorkbenchSave} disabled={saving} style={primaryButtonStyle}>
              {saving ? '保存中...' : '保存记忆策略'}
            </button>
          </section>
        )}
      </>
    )
  }

  const renderAdminSettings = () => {
    if (!isAdmin) return <div style={mutedBoxStyle}>当前账号没有管理权限。</div>
    if (!adminSettings) return <div style={mutedBoxStyle}>加载管理设置中...</div>

    return (
      <>
        <SectionTabs
          value={adminSection}
          onChange={value => setAdminSection(value as AdminSection)}
          items={[
            { key: 'platform', label: '平台默认值', icon: Gauge },
            { key: 'governance', label: '治理策略', icon: BellRing },
          ]}
        />

        {adminSection === 'platform' ? (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Gauge size={16} />}
              title="平台默认值"
              description="这些配置会影响整个平台运行时的默认行为。"
            />
            <InlineField label="图表导出路径">
              <input
                value={adminSettings.charts_path}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, charts_path: event.target.value } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="系统默认报告格式">
              <select
                value={adminSettings.report_default_format}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, report_default_format: event.target.value as AdminSettings['report_default_format'] } : prev)}
                style={fieldStyle}
              >
                <option value="md">Markdown</option>
                <option value="pdf">PDF</option>
              </select>
            </InlineField>
            <button onClick={handleAdminSave} disabled={saving} style={primaryButtonStyle}>
              {saving ? '保存中...' : '保存平台设置'}
            </button>
          </section>
        ) : (
          <section style={cardStyle}>
            <SectionHeader
              icon={<BellRing size={16} />}
              title="治理策略"
              description="统一控制全局默认的上下文压缩行为，普通用户可在工作台设置中做个人覆盖。"
            />
            <ToggleRow
              label="全局启用自动上下文压缩"
              description="关闭后，新用户默认不会自动生成上下文摘要。"
              checked={adminSettings.context_auto_compress_enabled}
              onChange={checked => setAdminSettings(prev => prev ? { ...prev, context_auto_compress_enabled: checked } : prev)}
            />
            <InlineField label="默认自动压缩阈值">
              <input
                type="number"
                min={8}
                max={200}
                value={adminSettings.context_auto_compress_threshold}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, context_auto_compress_threshold: Number(event.target.value) || 24 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="默认摘要刷新间隔">
              <input
                type="number"
                min={1}
                max={100}
                value={adminSettings.context_summary_refresh_interval}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, context_summary_refresh_interval: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="默认摘要模式最近消息数">
              <input
                type="number"
                min={1}
                max={50}
                value={adminSettings.recent_messages_with_summary}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, recent_messages_with_summary: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <button onClick={handleAdminSave} disabled={saving} style={primaryButtonStyle}>
              {saving ? '保存中...' : '保存治理策略'}
            </button>
          </section>
        )}
      </>
    )
  }

  return (
    <AppShell>
      <div style={{ flex: 1, overflowY: 'auto', padding: '32px 24px 40px' }}>
        <div style={{ maxWidth: '1180px', margin: '0 auto', display: 'grid', gap: '22px' }}>
          <header style={{ display: 'grid', gap: '8px' }}>
            <div style={{ color: 'var(--text-muted)', fontSize: '13px', letterSpacing: '0.12em' }}>
              SETTINGS
            </div>
            <h1 style={{ margin: 0, color: 'var(--text-bright)', fontSize: '34px', letterSpacing: '-0.04em' }}>
              设置
            </h1>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px', lineHeight: 1.7 }}>
              按“我的设置 / 工作台设置 / 管理设置”分层管理默认规则。数据源、知识库与报告导出仍在各自页面完成日常操作。
            </p>
          </header>

          {error && <div style={errorStyle}>{error}</div>}
          {message && <div style={successStyle}>{message}</div>}

          <div style={{ display: 'grid', gridTemplateColumns: '280px minmax(0, 1fr)', gap: '20px', alignItems: 'start' }}>
            <aside style={sidebarCardStyle}>
              {scopeMeta.map(item => {
                const Icon = item.icon
                const active = scope === item.key
                return (
                  <button
                    key={item.key}
                    onClick={() => setScope(item.key)}
                    style={{
                      ...scopeButtonStyle,
                      border: active ? '1px solid color-mix(in srgb, var(--brand) 28%, transparent)' : '1px solid transparent',
                      background: active ? 'color-mix(in srgb, var(--brand) 10%, transparent)' : 'transparent',
                      color: active ? 'var(--text-bright)' : 'var(--text)',
                    }}
                  >
                    <div style={scopeIconStyle}><Icon size={16} /></div>
                    <div>
                      <div style={{ fontWeight: 700, fontSize: '14px' }}>{item.label}</div>
                      <div style={{ color: 'var(--text-muted)', fontSize: '12px', marginTop: '4px', lineHeight: 1.6 }}>
                        {item.desc}
                      </div>
                    </div>
                  </button>
                )
              })}
            </aside>

            <div style={{ display: 'grid', gap: '18px' }}>
              {loading ? (
                <div style={mutedBoxStyle}>正在加载设置...</div>
              ) : scope === 'my' ? (
                renderMySettings()
              ) : scope === 'workbench' ? (
                renderWorkbenchSettings()
              ) : (
                renderAdminSettings()
              )}
            </div>
          </div>
        </div>
      </div>
    </AppShell>
  )
}

function SectionHeader({
  icon,
  title,
  description,
}: {
  icon: ReactNode
  title: string
  description: string
}) {
  return (
    <div style={sectionHeaderStyle}>
      <div style={iconWrapStyle}>{icon}</div>
      <div>
        <div style={sectionTitleStyle}>{title}</div>
        <div style={sectionDescStyle}>{description}</div>
      </div>
    </div>
  )
}

function SectionTabs({
  value,
  onChange,
  items,
}: {
  value: string
  onChange: (value: string) => void
  items: Array<{ key: string; label: string; icon: React.ComponentType<{ size?: number }> }>
}) {
  return (
    <div style={{ display: 'flex', gap: '10px', flexWrap: 'wrap' }}>
      {items.map(item => {
        const Icon = item.icon
        const active = value === item.key
        return (
          <button
            key={item.key}
            onClick={() => onChange(item.key)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: '8px',
              borderRadius: '999px',
              border: active ? '1px solid color-mix(in srgb, var(--brand) 28%, transparent)' : '1px solid var(--layer-border)',
              background: active ? 'color-mix(in srgb, var(--brand) 10%, transparent)' : 'transparent',
              color: active ? 'var(--text-bright)' : 'var(--text)',
              padding: '10px 14px',
              cursor: 'pointer',
              fontSize: '13px',
              fontWeight: 600,
            }}
          >
            <Icon size={14} />
            {item.label}
          </button>
        )
      })}
    </div>
  )
}

function InlineField({
  label,
  children,
}: {
  label: string
  children: ReactNode
}) {
  return (
    <div style={inlineFieldStyle}>
      <div style={{ color: 'var(--text-muted)', fontSize: '13px' }}>{label}</div>
      <div>{children}</div>
    </div>
  )
}

function ToggleRow({
  label,
  description,
  checked,
  onChange,
}: {
  label: string
  description: string
  checked: boolean
  onChange: (checked: boolean) => void
}) {
  return (
    <button onClick={() => onChange(!checked)} style={toggleRowStyle}>
      <div>
        <div style={{ color: 'var(--text-bright)', fontWeight: 700, fontSize: '14px' }}>{label}</div>
        <div style={{ color: 'var(--text-muted)', fontSize: '12px', marginTop: '4px', lineHeight: 1.6 }}>
          {description}
        </div>
      </div>
      <div
        style={{
          width: '48px',
          height: '28px',
          borderRadius: '999px',
          background: checked ? 'var(--brand)' : 'rgba(255,255,255,0.08)',
          position: 'relative',
          transition: 'background 0.18s ease',
        }}
      >
        <div
          style={{
            position: 'absolute',
            top: '4px',
            left: checked ? '24px' : '4px',
            width: '20px',
            height: '20px',
            borderRadius: '50%',
            background: 'white',
            transition: 'left 0.18s ease',
          }}
        />
      </div>
    </button>
  )
}

const sidebarCardStyle: CSSProperties = {
  borderRadius: '24px',
  border: '1px solid var(--layer-border)',
  background: 'color-mix(in srgb, var(--surface) 88%, transparent)',
  padding: '12px',
  display: 'grid',
  gap: '10px',
}

const scopeButtonStyle: CSSProperties = {
  display: 'grid',
  gridTemplateColumns: '40px minmax(0, 1fr)',
  gap: '12px',
  borderRadius: '18px',
  padding: '14px',
  textAlign: 'left',
  cursor: 'pointer',
}

const scopeIconStyle: CSSProperties = {
  width: '40px',
  height: '40px',
  borderRadius: '14px',
  background: 'rgba(255,255,255,0.05)',
  display: 'grid',
  placeItems: 'center',
  color: 'var(--brand)',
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

const stackFieldStyle: CSSProperties = {
  display: 'grid',
  gap: '8px',
}

const inlineFieldStyle: CSSProperties = {
  display: 'grid',
  gridTemplateColumns: '220px minmax(0, 1fr)',
  gap: '16px',
  alignItems: 'center',
  padding: '10px 0',
}

const fieldStyle: CSSProperties = {
  width: '100%',
  borderRadius: '14px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.04)',
  color: 'var(--text)',
  padding: '12px 14px',
}

const labelStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
}

const metaTextStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '13px',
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

const dangerButtonStyle: CSSProperties = {
  border: '1px solid rgba(248,113,113,0.28)',
  borderRadius: '14px',
  background: 'rgba(248,113,113,0.08)',
  color: 'var(--error)',
  padding: '12px 16px',
  fontWeight: 700,
  cursor: 'pointer',
  display: 'inline-flex',
  alignItems: 'center',
  gap: '8px',
}

const mutedBoxStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px dashed var(--layer-border)',
  color: 'var(--text-muted)',
  padding: '18px 16px',
  textAlign: 'center',
}

const hintBoxStyle: CSSProperties = {
  borderRadius: '14px',
  border: '1px dashed var(--layer-border)',
  color: 'var(--text-muted)',
  padding: '12px 14px',
  fontSize: '13px',
  lineHeight: 1.6,
}

const dividerStyle: CSSProperties = {
  height: '1px',
  background: 'var(--layer-border)',
}

const toggleRowStyle: CSSProperties = {
  width: '100%',
  border: '1px solid var(--layer-border)',
  borderRadius: '16px',
  background: 'rgba(255,255,255,0.03)',
  padding: '14px 16px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: '16px',
  cursor: 'pointer',
  textAlign: 'left',
}

const errorStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px solid rgba(248,113,113,0.28)',
  background: 'rgba(248,113,113,0.08)',
  color: 'var(--error)',
  padding: '12px 14px',
  fontSize: '13px',
}

const successStyle: CSSProperties = {
  borderRadius: '16px',
  border: '1px solid rgba(34,197,94,0.28)',
  background: 'rgba(34,197,94,0.08)',
  color: 'var(--success)',
  padding: '12px 14px',
  fontSize: '13px',
}
