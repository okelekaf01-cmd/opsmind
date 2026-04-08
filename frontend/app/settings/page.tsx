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
  adminResetUserPassword,
  changePassword,
  getAdminUsers,
  getAdminSettings,
  getCurrentUser,
  getWorkbenchSettings,
  logout,
  updateAdminUser,
  updateAdminSettings,
  updateProfile,
  updateWorkbenchSettings,
  type AdminManagedUser,
} from '@/lib/api'
import { clearToken } from '@/lib/auth'
import type { AdminSettings, WorkbenchSettings } from '@/types'

type Scope = 'my' | 'workbench' | 'admin'
type MySection = 'profile' | 'security'
type WorkbenchSection = 'experience' | 'memory'
type AdminSection = 'platform' | 'governance' | 'users'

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
  const [currentUserId, setCurrentUserId] = useState('')
  const [isAdmin, setIsAdmin] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [message, setMessage] = useState<string | null>(null)
  const [oldPassword, setOldPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [workbench, setWorkbench] = useState<WorkbenchSettings | null>(null)
  const [adminSettings, setAdminSettings] = useState<AdminSettings | null>(null)
  const [adminUsers, setAdminUsers] = useState<AdminManagedUser[]>([])
  const [adminUsersLoading, setAdminUsersLoading] = useState(false)
  const [adminUsersError, setAdminUsersError] = useState<string | null>(null)
  const [adminUsersMessage, setAdminUsersMessage] = useState<string | null>(null)
  const [adminUserDrafts, setAdminUserDrafts] = useState<Record<string, string>>({})
  const [adminPasswordDrafts, setAdminPasswordDrafts] = useState<
    Record<string, { password: string; confirm: string }>
  >({})
  const [adminSavingUserId, setAdminSavingUserId] = useState<string | null>(null)
  const [adminResettingUserId, setAdminResettingUserId] = useState<string | null>(null)

  const scopeMeta = useMemo(() => {
    const items: Array<{ key: Scope; label: string; desc: string; icon: typeof UserRound }> = [
      { key: 'my' as const, label: 'My settings', desc: 'Profile, login security, and notification preferences.', icon: UserRound },
      { key: 'workbench' as const, label: 'Workbench', desc: 'Default home, theme, and context memory behavior.', icon: LayoutGrid },
    ]
    if (isAdmin) {
      items.push({
        key: 'admin' as const,
        label: 'Admin settings',
        desc: 'Platform defaults, governance, and user management.',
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
        setCurrentUserId(user.id)
        setDisplayName(user.display_name)
        setEmail(user.email)
        setIsAdmin(user.is_admin)
        setWorkbench(nextWorkbench)
        persistWorkbenchLocalPreferences(nextWorkbench)

        if (user.is_admin) {
          const nextAdminSettings = await getAdminSettings()
          setAdminSettings(nextAdminSettings)
          try {
            const nextAdminUsers = await getAdminUsers()
            setAdminUsers(nextAdminUsers)
            setAdminUserDrafts(
              Object.fromEntries(
                nextAdminUsers.map(account => [account.id, account.display_name]),
              ),
            )
            setAdminPasswordDrafts({})
            setAdminUsersError(null)
          } catch (adminUsersErr) {
            setAdminUsersError(
              adminUsersErr instanceof Error ? adminUsersErr.message : 'Failed to load users',
            )
          }
        } else {
          setAdminSettings(null)
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load settings')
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
      setMessage('Profile saved')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save profile')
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
      setMessage('Password updated')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to change password')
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
      setMessage('Workbench settings saved')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save workbench settings')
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
      setMessage('Admin settings saved')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save admin settings')
    } finally {
      setSaving(false)
    }
  }

  const loadAdminUsers = async (options?: { silent?: boolean }) => {
    if (!isAdmin) return
    const silent = options?.silent ?? false
    if (!silent) {
      setAdminUsersLoading(true)
    }
    setAdminUsersError(null)
    setAdminUsersMessage(null)
    try {
      const nextUsers = await getAdminUsers()
      setAdminUsers(nextUsers)
      setAdminUserDrafts(
        Object.fromEntries(nextUsers.map(account => [account.id, account.display_name])),
      )
      setAdminPasswordDrafts({})
      if (!silent) {
        setAdminUsersMessage('User list refreshed')
      }
    } catch (err) {
      setAdminUsersError(err instanceof Error ? err.message : 'Failed to load users')
    } finally {
      setAdminUsersLoading(false)
    }
  }

  const updateAdminUserDisplayName = async (user: AdminManagedUser) => {
    const nextDisplayName = (adminUserDrafts[user.id] ?? user.display_name).trim()
    setAdminSavingUserId(user.id)
    setAdminUsersError(null)
    setAdminUsersMessage(null)
    try {
      const updated = await updateAdminUser(user.id, { display_name: nextDisplayName })
      setAdminUsers(prev => prev.map(item => (item.id === updated.id ? updated : item)))
      setAdminUserDrafts(prev => ({ ...prev, [updated.id]: updated.display_name }))
      setAdminUsersMessage(`Updated display name for ${updated.email}`)
    } catch (err) {
      setAdminUsersError(err instanceof Error ? err.message : 'Failed to update user')
    } finally {
      setAdminSavingUserId(null)
    }
  }

  const toggleAdminUserActive = async (user: AdminManagedUser) => {
    if (user.id === currentUserId) {
      setAdminUsersError('You cannot disable the current account here')
      return
    }
    setAdminSavingUserId(user.id)
    setAdminUsersError(null)
    setAdminUsersMessage(null)
    try {
      const updated = await updateAdminUser(user.id, { is_active: !user.is_active })
      setAdminUsers(prev => prev.map(item => (item.id === updated.id ? updated : item)))
      setAdminUsersMessage(`${updated.email} is now ${updated.is_active ? 'enabled' : 'disabled'}`)
    } catch (err) {
      setAdminUsersError(err instanceof Error ? err.message : 'Failed to update user status')
    } finally {
      setAdminSavingUserId(null)
    }
  }

  const resetAdminUserPassword = async (user: AdminManagedUser) => {
    const draft = adminPasswordDrafts[user.id] ?? { password: '', confirm: '' }
    if (!draft.password.trim()) {
      setAdminUsersError('Please enter a new password')
      return
    }
    if (draft.password !== draft.confirm) {
      setAdminUsersError('The two password entries do not match')
      return
    }
    setAdminResettingUserId(user.id)
    setAdminUsersError(null)
    setAdminUsersMessage(null)
    try {
      await adminResetUserPassword(user.id, draft.password)
      setAdminPasswordDrafts(prev => ({ ...prev, [user.id]: { password: '', confirm: '' } }))
      setAdminUsersMessage(`Password reset for ${user.email}`)
    } catch (err) {
      setAdminUsersError(err instanceof Error ? err.message : 'Failed to reset password')
    } finally {
      setAdminResettingUserId(null)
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
          { key: 'profile', label: 'Profile', icon: UserRound },
          { key: 'security', label: 'Security', icon: ShieldCheck },
        ]}
      />

      {mySection === 'profile' ? (
        <section style={cardStyle}>
          <SectionHeader
            icon={<UserRound size={16} />}
            title="Profile"
            description="Update the display name shown to other users. Email stays read-only."
          />
          <label style={stackFieldStyle}>
            <span style={labelStyle}>Email</span>
            <input value={email} readOnly style={{ ...fieldStyle, opacity: 0.72 }} />
          </label>
          <label style={stackFieldStyle}>
            <span style={labelStyle}>Display name</span>
            <input value={displayName} onChange={event => setDisplayName(event.target.value)} style={fieldStyle} />
          </label>
          <div style={metaTextStyle}>{isAdmin ? 'Admin account' : 'Regular account'}</div>
          <button onClick={handleProfileSave} disabled={saving} style={primaryButtonStyle}>
            {saving ? 'Saving...' : 'Save profile'}
          </button>
        </section>
      ) : (
        <section style={cardStyle}>
          <SectionHeader
            icon={<ShieldCheck size={16} />}
            title="Security"
            description="Change the login password and sign out from this account when needed."
          />
          <label style={stackFieldStyle}>
            <span style={labelStyle}>Current password</span>
            <input type="password" value={oldPassword} onChange={event => setOldPassword(event.target.value)} style={fieldStyle} />
          </label>
          <label style={stackFieldStyle}>
            <span style={labelStyle}>New password</span>
            <input type="password" value={newPassword} onChange={event => setNewPassword(event.target.value)} style={fieldStyle} />
          </label>
          <button onClick={handlePasswordSave} disabled={saving || !oldPassword || !newPassword} style={primaryButtonStyle}>
            {saving ? 'Saving...' : 'Update password'}
          </button>
          <div style={dividerStyle} />
          <button onClick={handleLogout} style={dangerButtonStyle}>
            <LogOut size={16} />
            Sign out
          </button>
        </section>
      )}
    </>
  )

  const renderWorkbenchSettings = () => {
    if (!workbench) return <div style={mutedBoxStyle}>Loading workbench settings...</div>

    return (
      <>
        <SectionTabs
          value={workbenchSection}
          onChange={value => setWorkbenchSection(value as WorkbenchSection)}
          items={[
            { key: 'experience', label: 'Experience', icon: Palette },
            { key: 'memory', label: 'Memory', icon: Blocks },
          ]}
        />

        {workbenchSection === 'experience' ? (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Palette size={16} />}
              title="Experience"
              description="These settings affect the default feel when users enter the workbench."
            />
            <InlineField label="Theme">
              <select
                value={workbench.theme}
                onChange={event => setWorkbench(prev => prev ? { ...prev, theme: event.target.value as WorkbenchSettings['theme'] } : prev)}
                style={fieldStyle}
              >
                <option value="dark">Dark</option>
                <option value="light">Light</option>
              </select>
            </InlineField>
            <InlineField label="Default home">
              <select
                value={workbench.default_home}
                onChange={event => setWorkbench(prev => prev ? { ...prev, default_home: event.target.value as WorkbenchSettings['default_home'] } : prev)}
                style={fieldStyle}
              >
                <option value="chat">Chat</option>
                <option value="knowledge">Knowledge</option>
                <option value="settings">Settings</option>
              </select>
            </InlineField>
            <InlineField label="Default report format">
              <select
                value={workbench.default_report_format}
                onChange={event => setWorkbench(prev => prev ? { ...prev, default_report_format: event.target.value as WorkbenchSettings['default_report_format'] } : prev)}
                style={fieldStyle}
              >
                <option value="md">Markdown</option>
                <option value="pdf">PDF</option>
              </select>
            </InlineField>
            <InlineField label="Notifications">
              <div style={hintBoxStyle}>
                Current behavior is page-level feedback. Email and in-app notifications can be added later.
              </div>
            </InlineField>
            <button onClick={handleWorkbenchSave} disabled={saving} style={primaryButtonStyle}>
              {saving ? 'Saving...' : 'Save workbench settings'}
            </button>
          </section>
        ) : (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Blocks size={16} />}
              title="Memory"
              description="Control when automatic context compression kicks in and how many messages are retained."
            />
            <ToggleRow
              label="Enable automatic context compression"
              description="When enabled, the system generates summaries for long conversations."
              checked={workbench.context_auto_compress_enabled}
              onChange={checked => setWorkbench(prev => prev ? { ...prev, context_auto_compress_enabled: checked } : prev)}
            />
            <InlineField label="Compression threshold">
              <input
                type="number"
                min={8}
                max={200}
                value={workbench.context_auto_compress_threshold}
                onChange={event => setWorkbench(prev => prev ? { ...prev, context_auto_compress_threshold: Number(event.target.value) || 24 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="Summary refresh interval">
              <input
                type="number"
                min={1}
                max={100}
                value={workbench.context_summary_refresh_interval}
                onChange={event => setWorkbench(prev => prev ? { ...prev, context_summary_refresh_interval: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="Recent messages kept">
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
              {saving ? 'Saving...' : 'Save memory settings'}
            </button>
          </section>
        )}
      </>
    )
  }
  const renderAdminUsers = () => {
    if (adminUsersLoading && adminUsers.length === 0) {
      return <div style={mutedBoxStyle}>Loading users...</div>
    }

    return (
      <section style={cardStyle}>
        <SectionHeader
          icon={<UserRound size={16} />}
          title="User Management"
          description="View users, edit display names, enable or disable accounts, and reset passwords."
        />

        <div style={adminPanelMetaStyle}>
          <div style={{ color: 'var(--text-muted)', fontSize: '13px' }}>
            {adminUsers.length} users
          </div>
          <button onClick={() => void loadAdminUsers()} disabled={adminUsersLoading} style={secondaryButtonStyle}>
            {adminUsersLoading ? 'Refreshing...' : 'Refresh list'}
          </button>
        </div>

        {adminUsersError && <div style={errorStyle}>{adminUsersError}</div>}
        {adminUsersMessage && <div style={successStyle}>{adminUsersMessage}</div>}

        <div style={adminUsersListStyle}>
          {adminUsers.map(user => {
            const displayNameDraft = adminUserDrafts[user.id] ?? user.display_name
            const passwordDraft = adminPasswordDrafts[user.id] ?? { password: '', confirm: '' }
            const isSelf = user.id === currentUserId
            const isBusy = adminSavingUserId === user.id || adminResettingUserId === user.id
            const hasDisplayNameChange = displayNameDraft.trim() !== user.display_name
            const passwordMismatch = Boolean(passwordDraft.password) && passwordDraft.password !== passwordDraft.confirm

            return (
              <article key={user.id} style={adminUserCardStyle}>
                <div style={adminUserCardTopStyle}>
                  <div style={{ display: 'grid', gap: '6px' }}>
                    <div style={adminUserTitleStyle}>{displayNameDraft || user.display_name || user.email}</div>
                    <div style={adminUserMetaStyle}>
                      {user.email}
                      <span style={adminUserMetaDotStyle}>·</span>
                      {user.auth_provider || 'local'}
                      <span style={adminUserMetaDotStyle}>·</span>
                      {user.last_login_at ? `Last login ${user.last_login_at}` : 'Never logged in'}
                    </div>
                  </div>

                  <div style={adminUserBadgeRowStyle}>
                    <span style={userBadgeStyle(user.is_active ? 'active' : 'inactive')}>
                      {user.is_active ? 'Active' : 'Disabled'}
                    </span>
                    {user.is_admin && <span style={userBadgeStyle('admin')}>Admin</span>}
                    {isSelf && <span style={userBadgeStyle('self')}>Current user</span>}
                  </div>
                </div>

                <div style={adminUserFormGridStyle}>
                  <label style={stackFieldStyle}>
                    <span style={labelStyle}>Display name</span>
                    <input
                      value={displayNameDraft}
                      onChange={event =>
                        setAdminUserDrafts(prev => ({
                          ...prev,
                          [user.id]: event.target.value,
                        }))
                      }
                      style={fieldStyle}
                    />
                  </label>

                  <div style={adminUserActionRowStyle}>
                    <button
                      onClick={() => void updateAdminUserDisplayName(user)}
                      disabled={isBusy || !hasDisplayNameChange}
                      style={primaryButtonStyle}
                    >
                      {adminSavingUserId === user.id ? 'Saving...' : 'Save name'}
                    </button>
                    <button
                      onClick={() => void toggleAdminUserActive(user)}
                      disabled={isBusy || isSelf}
                      style={secondaryButtonStyle}
                    >
                      {user.is_active ? 'Disable user' : 'Enable user'}
                    </button>
                  </div>

                  <label style={stackFieldStyle}>
                    <span style={labelStyle}>Reset password</span>
                    <input
                      type="password"
                      value={passwordDraft.password}
                      onChange={event =>
                        setAdminPasswordDrafts(prev => ({
                          ...prev,
                          [user.id]: {
                            password: event.target.value,
                            confirm: prev[user.id]?.confirm ?? '',
                          },
                        }))
                      }
                      style={fieldStyle}
                      placeholder="Enter a new password"
                    />
                  </label>
                  <label style={stackFieldStyle}>
                    <span style={labelStyle}>Confirm password</span>
                    <input
                      type="password"
                      value={passwordDraft.confirm}
                      onChange={event =>
                        setAdminPasswordDrafts(prev => ({
                          ...prev,
                          [user.id]: {
                            password: prev[user.id]?.password ?? '',
                            confirm: event.target.value,
                          },
                        }))
                      }
                      style={fieldStyle}
                      placeholder="Re-enter the new password"
                    />
                  </label>

                  <div style={adminUserActionRowStyle}>
                    <button
                      onClick={() => void resetAdminUserPassword(user)}
                      disabled={isBusy || !passwordDraft.password || !passwordDraft.confirm || passwordMismatch}
                      style={primaryButtonStyle}
                    >
                      {adminResettingUserId === user.id ? 'Resetting...' : 'Reset password'}
                    </button>
                    <div style={adminUserHintStyle}>
                      {isSelf
                        ? 'Use your personal settings page for your own password when possible.'
                        : 'Share the new password with the user after resetting it.'}
                    </div>
                  </div>
                </div>
              </article>
            )
          })}

          {adminUsers.length === 0 && !adminUsersLoading && (
            <div style={mutedBoxStyle}>No managed users found.</div>
          )}
        </div>
      </section>
    )
  }

  const renderAdminSettings = () => {
    if (!isAdmin) return <div style={mutedBoxStyle}>Current account does not have admin access.</div>
    if (!adminSettings) return <div style={mutedBoxStyle}>Loading admin settings...</div>

    return (
      <>
        <SectionTabs
          value={adminSection}
          onChange={value => setAdminSection(value as AdminSection)}
          items={[
            { key: 'platform', label: 'Platform Defaults', icon: Gauge },
            { key: 'governance', label: 'Governance', icon: BellRing },
            { key: 'users', label: 'Users', icon: UserRound },
          ]}
        />

        {adminSection === 'users' ? (
          renderAdminUsers()
        ) : adminSection === 'platform' ? (
          <section style={cardStyle}>
            <SectionHeader
              icon={<Gauge size={16} />}
              title="Platform Defaults"
              description="These settings affect system-wide default behavior."
            />
            <InlineField label="Charts output path">
              <input
                value={adminSettings.charts_path}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, charts_path: event.target.value } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="Default report format">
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
              {saving ? 'Saving...' : 'Save platform defaults'}
            </button>
          </section>
        ) : (
          <section style={cardStyle}>
            <SectionHeader
              icon={<BellRing size={16} />}
              title="Governance"
              description="Control global context-compression defaults for all users."
            />
            <ToggleRow
              label="Enable automatic context compression"
              description="When enabled, the system automatically summarizes long conversations."
              checked={adminSettings.context_auto_compress_enabled}
              onChange={checked => setAdminSettings(prev => prev ? { ...prev, context_auto_compress_enabled: checked } : prev)}
            />
            <InlineField label="Compression threshold">
              <input
                type="number"
                min={8}
                max={200}
                value={adminSettings.context_auto_compress_threshold}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, context_auto_compress_threshold: Number(event.target.value) || 24 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="Summary refresh interval">
              <input
                type="number"
                min={1}
                max={100}
                value={adminSettings.context_summary_refresh_interval}
                onChange={event => setAdminSettings(prev => prev ? { ...prev, context_summary_refresh_interval: Number(event.target.value) || 8 } : prev)}
                style={fieldStyle}
              />
            </InlineField>
            <InlineField label="Recent messages kept in summary mode">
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
              {saving ? 'Saving...' : 'Save governance settings'}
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
              Settings
            </h1>
            <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '14px', lineHeight: 1.7 }}>
              Manage personal, workbench, and admin defaults from one place. Data sources, knowledge, and report exports stay in their own pages.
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
                <div style={mutedBoxStyle}>Loading settings...</div>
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

function userBadgeStyle(kind: 'active' | 'inactive' | 'admin' | 'self'): CSSProperties {
  const palette: Record<'active' | 'inactive' | 'admin' | 'self', { background: string; color: string; border: string }> = {
    active: {
      background: 'rgba(34,197,94,0.12)',
      color: 'var(--success)',
      border: '1px solid rgba(34,197,94,0.24)',
    },
    inactive: {
      background: 'rgba(148,163,184,0.12)',
      color: 'var(--text-muted)',
      border: '1px solid rgba(148,163,184,0.2)',
    },
    admin: {
      background: 'rgba(99,102,241,0.12)',
      color: 'color-mix(in srgb, var(--brand) 72%, white)',
      border: '1px solid rgba(99,102,241,0.24)',
    },
    self: {
      background: 'rgba(251,191,36,0.12)',
      color: 'color-mix(in srgb, #f59e0b 72%, white)',
      border: '1px solid rgba(251,191,36,0.24)',
    },
  }
  const current = palette[kind]
  return {
    display: 'inline-flex',
    alignItems: 'center',
    borderRadius: '999px',
    padding: '6px 10px',
    fontSize: '12px',
    fontWeight: 700,
    letterSpacing: '0.01em',
    background: current.background,
    color: current.color,
    border: current.border,
  }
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

const secondaryButtonStyle: CSSProperties = {
  border: '1px solid var(--layer-border)',
  borderRadius: '14px',
  background: 'rgba(255,255,255,0.03)',
  color: 'var(--text)',
  padding: '12px 16px',
  fontWeight: 700,
  cursor: 'pointer',
}

const adminPanelMetaStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: '12px',
  flexWrap: 'wrap',
}

const adminUsersListStyle: CSSProperties = {
  display: 'grid',
  gap: '14px',
}

const adminUserCardStyle: CSSProperties = {
  borderRadius: '20px',
  border: '1px solid var(--layer-border)',
  background: 'rgba(255,255,255,0.03)',
  padding: '16px',
  display: 'grid',
  gap: '14px',
}

const adminUserCardTopStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  gap: '12px',
  flexWrap: 'wrap',
}

const adminUserTitleStyle: CSSProperties = {
  color: 'var(--text-bright)',
  fontWeight: 700,
  fontSize: '15px',
}

const adminUserMetaStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  color: 'var(--text-muted)',
  fontSize: '12px',
  flexWrap: 'wrap',
}

const adminUserMetaDotStyle: CSSProperties = {
  color: 'var(--text-muted)',
}

const adminUserBadgeRowStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  flexWrap: 'wrap',
}

const adminUserFormGridStyle: CSSProperties = {
  display: 'grid',
  gap: '12px',
}

const adminUserActionRowStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  gap: '12px',
  flexWrap: 'wrap',
}

const adminUserHintStyle: CSSProperties = {
  color: 'var(--text-muted)',
  fontSize: '12px',
  lineHeight: 1.6,
  maxWidth: '360px',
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


