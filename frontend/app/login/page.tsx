'use client'

import { useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent } from 'react'
import { useRouter } from 'next/navigation'
import { Eye, EyeOff, Sparkles, UserPlus } from 'lucide-react'
import { getCurrentUser, getFeishuAuthorizeUrl, getWorkbenchSettings, login, register, sendEmailCode } from '@/lib/api'
import { Mail } from 'lucide-react'
import { clearToken, getWorkbenchHomePath, isAuthenticated, sanitizeNextPath, setToken } from '@/lib/auth'
import { feishuAutoLogin, isFeishuEnv } from '@/lib/feishu'

type AuthMode = 'login' | 'register'

function resolvePostAuthPath(nextPath: string | null, defaultHome?: string | null): string {
  return sanitizeNextPath(nextPath) || getWorkbenchHomePath(defaultHome)
}

function readNextPath(): string | null {
  if (typeof window === 'undefined') return null
  return new URLSearchParams(window.location.search).get('next')
}

export default function LoginPage() {
  const router = useRouter()

  const [mode, setMode] = useState<AuthMode>('login')
  const [displayName, setDisplayName] = useState('')
  const [email, setEmail] = useState('')
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [sendingCode, setSendingCode] = useState(false)
  const [countdown, setCountdown] = useState(0)
  const countdownRef = useRef<ReturnType<typeof setInterval> | null>(null)
  const [bootstrapping, setBootstrapping] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [feishuLoading, setFeishuLoading] = useState(false)

  useEffect(() => {
    const nextPath = readNextPath()

    // 飞书 OAuth 回调：URL 携带 feishu_token 时直接存储并跳转
    const params = new URLSearchParams(window.location.search)
    const feishuToken = params.get('feishu_token')
    const urlError = params.get('error')
    if (feishuToken) {
      setToken(feishuToken)
      const dest = resolvePostAuthPath(nextPath, null)
      getWorkbenchSettings()
        .then(s => router.replace(resolvePostAuthPath(nextPath, s.default_home)))
        .catch(() => router.replace(dest))
      return
    }
    if (urlError) {
      setError(decodeURIComponent(urlError))
    }

    if (!isAuthenticated()) {
      if (isFeishuEnv()) {
        feishuAutoLogin()
          .then(token => {
            setToken(token)
            return getWorkbenchSettings()
              .then(s => router.replace(resolvePostAuthPath(nextPath, s.default_home)))
              .catch(() => router.replace(resolvePostAuthPath(nextPath, null)))
          })
          .catch(err => {
            setError('飞书自动登录失败：' + (err instanceof Error ? err.message : String(err)))
            setBootstrapping(false)
          })
        return
      }
      setBootstrapping(false)
      return
    }

    let cancelled = false
    Promise.all([getCurrentUser(), getWorkbenchSettings()])
      .then(([, settings]) => {
        if (!cancelled) {
          router.replace(resolvePostAuthPath(nextPath, settings.default_home))
        }
      })
      .catch(() => {
        clearToken()
        if (!cancelled) {
          setBootstrapping(false)
        }
      })

    return () => {
      cancelled = true
    }
  }, [router])

  const heading = useMemo(
    () => ({
      login: {
        eyebrow: 'Welcome back',
        title: 'Sign in to OpsMind',
        description: 'Use your email and password to access the workspace, knowledge base, and analytics tools.',
        action: 'Sign in',
        switchText: 'Need an account? Create one',
      },
      register: {
        eyebrow: 'Create account',
        title: 'Start with an OpsMind account',
        description: 'Enter your email, get a verification code, then set your password.',
        action: 'Create account',
        switchText: 'Already have an account? Sign in',
      },
    }[mode]),
    [mode],
  )

  const passwordsMismatch =
    mode === 'register' &&
    confirmPassword.length > 0 &&
    password !== confirmPassword

  const canSubmit =
    !!email.trim() &&
    !!password &&
    (mode === 'login' || (!passwordsMismatch && code.length === 6))

  const switchMode = (nextMode: AuthMode) => {
    setMode(nextMode)
    setError(null)
    setCode('')
    setPassword('')
    setConfirmPassword('')
    setShowPassword(false)
    setShowConfirmPassword(false)
    if (countdownRef.current) clearInterval(countdownRef.current)
    setCountdown(0)
  }

  const handleSendCode = async () => {
    if (!email.trim() || sendingCode || countdown > 0) return
    setSendingCode(true)
    setError(null)
    try {
      await sendEmailCode(email.trim())
      setCountdown(60)
      countdownRef.current = setInterval(() => {
        setCountdown(prev => {
          if (prev <= 1) {
            clearInterval(countdownRef.current!)
            return 0
          }
          return prev - 1
        })
      }, 1000)
    } catch (err) {
      setError(err instanceof Error ? normalizeErrorMessage(err.message) : '发送失败，请稍后重试')
    } finally {
      setSendingCode(false)
    }
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setLoading(true)
    setError(null)

    try {
      if (mode === 'register' && password !== confirmPassword) {
        throw new Error('The two passwords do not match')
      }

      if (mode === 'register') {
        const response = await register(email.trim(), password, code, displayName.trim() || undefined)
        setToken(response.access_token)
        const nextPath = readNextPath()
        let destination = resolvePostAuthPath(nextPath, null)
        try {
          const settings = await getWorkbenchSettings()
          destination = resolvePostAuthPath(nextPath, settings.default_home)
        } catch { /* ignore */ }
        router.replace(destination)
        return
      }

      const response = await login(email.trim(), password)
      setToken(response.access_token)

      const nextPath = readNextPath()
      let destination = resolvePostAuthPath(nextPath, null)
      try {
        const settings = await getWorkbenchSettings()
        destination = resolvePostAuthPath(nextPath, settings.default_home)
      } catch {
        // Fall back to the default authenticated route if settings are temporarily unavailable.
      }

      router.replace(destination)
    } catch (err) {
      setError(err instanceof Error ? normalizeErrorMessage(err.message) : 'Request failed. Please try again.')
    } finally {
      setLoading(false)
    }
  }

  if (bootstrapping) {
    return (
      <div
        style={{
          minHeight: '100%',
          display: 'grid',
          placeItems: 'center',
          background:
            'radial-gradient(circle at top, rgba(164, 112, 53, 0.16), transparent 28%), linear-gradient(180deg, #181410 0%, #0e0b09 100%)',
          color: 'rgba(255,255,255,0.72)',
          fontSize: '14px',
        }}
      >
        Checking session...
      </div>
    )
  }

  return (
    <div className="login-shell">
      <div className="login-glow login-glow-a" />
      <div className="login-glow login-glow-b" />

      <form className="login-card" onSubmit={handleSubmit}>
        <div className="login-brand">
          <div className="login-brand-mark">
            <Sparkles size={18} />
          </div>
          <div>
            <div className="login-eyebrow">{heading.eyebrow}</div>
            <h1 className="login-title">{heading.title}</h1>
            <p className="login-description">{heading.description}</p>
          </div>
        </div>

        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={mode === 'login' ? 'auth-tab active' : 'auth-tab'}
            onClick={() => switchMode('login')}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'register'}
            className={mode === 'register' ? 'auth-tab active' : 'auth-tab'}
            onClick={() => switchMode('register')}
          >
            Register
          </button>
        </div>

        {mode === 'register' && (
          <label className="field">
            <span className="field-label">Display name</span>
            <input
              value={displayName}
              onChange={event => setDisplayName(event.target.value)}
              placeholder="For example: Alice"
              style={inputStyle}
              autoComplete="nickname"
            />
          </label>
        )}

        <label className="field">
          <span className="field-label">Email</span>
          <div className="input-shell">
            <Mail size={16} className="input-icon" />
            <input
              type="email"
              value={email}
              onChange={event => setEmail(event.target.value)}
              placeholder="you@example.com"
              style={{ ...inputStyle, paddingLeft: '38px', paddingRight: mode === 'register' ? '110px' : '14px' }}
              autoComplete="email"
              required
            />
            {mode === 'register' && (
              <button
                type="button"
                onClick={handleSendCode}
                disabled={sendingCode || countdown > 0 || !email.trim()}
                className="send-code-button"
              >
                {sendingCode ? '发送中' : countdown > 0 ? `${countdown}s` : '发送验证码'}
              </button>
            )}
          </div>
        </label>

        {mode === 'register' && (
          <label className="field">
            <span className="field-label">验证码</span>
            <input
              type="text"
              inputMode="numeric"
              maxLength={6}
              value={code}
              onChange={event => setCode(event.target.value.replace(/\D/g, ''))}
              placeholder="输入6位验证码"
              style={inputStyle}
              autoComplete="one-time-code"
            />
          </label>
        )}

        <label className="field">
          <span className="field-label">Password</span>
          <div className="input-shell">
            <input
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={event => setPassword(event.target.value)}
              placeholder="Enter your password"
              style={{ ...inputStyle, paddingRight: '44px' }}
              autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
              minLength={8}
              required
            />
            <button
              type="button"
              onClick={() => setShowPassword(value => !value)}
              className="icon-button"
              aria-label={showPassword ? 'Hide password' : 'Show password'}
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </label>

        {mode === 'register' && (
          <label className="field">
            <span className="field-label">Confirm password</span>
            <div className="input-shell">
              <input
                type={showConfirmPassword ? 'text' : 'password'}
                value={confirmPassword}
                onChange={event => setConfirmPassword(event.target.value)}
                placeholder="Enter the password again"
                style={{ ...inputStyle, paddingRight: '44px' }}
                autoComplete="new-password"
                minLength={8}
                required
              />
              <button
                type="button"
                onClick={() => setShowConfirmPassword(value => !value)}
                className="icon-button"
                aria-label={showConfirmPassword ? 'Hide confirmation password' : 'Show confirmation password'}
              >
                {showConfirmPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </label>
        )}

        {passwordsMismatch && (
          <div className="error-box">The two passwords do not match.</div>
        )}
        {error && <div className="error-box">{error}</div>}

        <button type="submit" disabled={loading || !canSubmit} className="submit-button">
          {loading ? 'Working...' : heading.action}
        </button>

        <button
          type="button"
          onClick={() => switchMode(mode === 'login' ? 'register' : 'login')}
          className="mode-switch"
        >
          <UserPlus size={16} />
          {heading.switchText}
        </button>

        <div className="divider-row">
          <span className="divider-line" />
          <span className="divider-text">或</span>
          <span className="divider-line" />
        </div>

        <button
          type="button"
          disabled={feishuLoading}
          className="feishu-button"
          onClick={async () => {
            setFeishuLoading(true)
            setError(null)
            try {
              const nextPath = readNextPath() ?? '/chat'
              const { authorize_url } = await getFeishuAuthorizeUrl(nextPath)
              window.location.href = authorize_url
            } catch (err) {
              setError(err instanceof Error ? err.message : '飞书登录暂不可用')
              setFeishuLoading(false)
            }
          }}
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path d="M12 2C6.477 2 2 6.477 2 12s4.477 10 10 10 10-4.477 10-10S17.523 2 12 2z" fill="#00D6B9" opacity=".15"/>
            <path d="M8.5 8.5L12 5l3.5 3.5L12 12 8.5 8.5zM5 12l3.5-3.5L12 12l-3.5 3.5L5 12zM8.5 15.5L12 12l3.5 3.5L12 19l-3.5-3.5zM12 12l3.5-3.5L19 12l-3.5 3.5L12 12z" fill="#00D6B9"/>
          </svg>
          {feishuLoading ? '跳转中...' : '飞书账号登录'}
        </button>

        <a href="/" className="back-home">
          ← 返回首页
        </a>
      </form>

      <style jsx>{shellStyles}</style>
    </div>
  )
}

const shellStyles = `
        .login-shell {
          position: relative;
          min-height: 100%;
          display: grid;
          place-items: center;
          padding: 32px 20px;
          overflow: hidden;
          background:
            radial-gradient(circle at top, rgba(164, 112, 53, 0.16), transparent 28%),
            radial-gradient(circle at bottom right, rgba(255, 255, 255, 0.05), transparent 24%),
            linear-gradient(180deg, #181410 0%, #0e0b09 100%);
        }

        .login-glow {
          position: absolute;
          border-radius: 999px;
          filter: blur(32px);
          opacity: 0.8;
          pointer-events: none;
        }

        .login-glow-a {
          width: 220px;
          height: 220px;
          top: -40px;
          left: -70px;
          background: rgba(216, 160, 92, 0.16);
        }

        .login-glow-b {
          width: 280px;
          height: 280px;
          bottom: -120px;
          right: -90px;
          background: rgba(255, 255, 255, 0.05);
        }

        .login-card {
          position: relative;
          z-index: 1;
          width: 100%;
          max-width: 460px;
          border-radius: 28px;
          border: 1px solid rgba(255, 255, 255, 0.08);
          background: rgba(20, 16, 12, 0.92);
          box-shadow: 0 24px 80px rgba(0, 0, 0, 0.28);
          padding: 32px 28px;
          color: white;
          display: flex;
          flex-direction: column;
          gap: 16px;
          animation: loginRise 0.45s ease both;
        }

        .login-brand {
          display: flex;
          gap: 14px;
          align-items: flex-start;
        }

        .login-brand-mark {
          width: 42px;
          height: 42px;
          border-radius: 16px;
          display: grid;
          place-items: center;
          background: linear-gradient(135deg, rgba(216, 160, 92, 0.22), rgba(168, 106, 45, 0.18));
          color: #f7cc8f;
          flex-shrink: 0;
        }

        .login-eyebrow {
          font-size: 13px;
          letter-spacing: 0.16em;
          color: rgba(255, 255, 255, 0.54);
          text-transform: uppercase;
        }

        .login-title {
          margin: 6px 0 0;
          font-size: 32px;
          line-height: 1.08;
          letter-spacing: -0.04em;
        }

        .login-description {
          margin: 10px 0 0;
          color: rgba(255, 255, 255, 0.68);
          font-size: 14px;
          line-height: 1.7;
        }

        .auth-tabs {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 10px;
          padding: 4px;
          border-radius: 18px;
          background: rgba(255, 255, 255, 0.04);
          border: 1px solid rgba(255, 255, 255, 0.06);
        }

        .auth-tab {
          border: none;
          border-radius: 14px;
          background: transparent;
          color: rgba(255, 255, 255, 0.7);
          padding: 12px 14px;
          font-weight: 700;
          cursor: pointer;
        }

        .auth-tab.active {
          background: linear-gradient(135deg, #d8a05c 0%, #a86a2d 100%);
          color: #1f150d;
        }

        .field {
          display: grid;
          gap: 8px;
        }

        .field-label {
          font-size: 13px;
          color: rgba(255, 255, 255, 0.72);
        }

        .input-shell {
          position: relative;
        }

        .input-icon {
          position: absolute;
          top: 50%;
          left: 12px;
          transform: translateY(-50%);
          color: rgba(255, 255, 255, 0.45);
          pointer-events: none;
        }

        .send-code-button {
          position: absolute;
          top: 50%;
          right: 8px;
          transform: translateY(-50%);
          border: none;
          border-radius: 10px;
          background: rgba(216,160,92,0.18);
          color: #f7cc8f;
          padding: 6px 10px;
          font-size: 12px;
          font-weight: 700;
          cursor: pointer;
          white-space: nowrap;
        }

        .send-code-button:disabled {
          opacity: 0.5;
          cursor: not-allowed;
        }

        .icon-button {
          position: absolute;
          top: 50%;
          right: 10px;
          transform: translateY(-50%);
          border: none;
          background: transparent;
          color: rgba(255, 255, 255, 0.58);
          cursor: pointer;
          padding: 4px;
          display: grid;
          place-items: center;
        }

        .error-box {
          border-radius: 16px;
          border: 1px solid rgba(248, 113, 113, 0.35);
          background: rgba(248, 113, 113, 0.08);
          padding: 12px 14px;
          color: #fca5a5;
          font-size: 13px;
        }

        .submit-button {
          border: none;
          border-radius: 16px;
          padding: 14px 16px;
          background: linear-gradient(135deg, #d8a05c 0%, #a86a2d 100%);
          color: #1f150d;
          font-weight: 800;
          font-size: 15px;
          cursor: pointer;
        }

        .submit-button:disabled {
          cursor: not-allowed;
          opacity: 0.75;
        }

        .mode-switch {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 8px;
          border: 1px solid rgba(255, 255, 255, 0.08);
          border-radius: 16px;
          background: rgba(255, 255, 255, 0.03);
          color: rgba(255, 255, 255, 0.82);
          padding: 12px 16px;
          font-weight: 700;
          cursor: pointer;
        }

        .back-home {
          display: block;
          text-align: center;
          font-size: 13px;
          color: rgba(255, 255, 255, 0.38);
          text-decoration: none;
          padding: 4px 0;
        }

        .back-home:hover {
          color: rgba(255, 255, 255, 0.65);
        }

        .divider-row {
          display: flex;
          align-items: center;
          gap: 10px;
        }

        .divider-line {
          flex: 1;
          height: 1px;
          background: rgba(255, 255, 255, 0.08);
        }

        .divider-text {
          font-size: 12px;
          color: rgba(255, 255, 255, 0.35);
          white-space: nowrap;
        }

        .feishu-button {
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 8px;
          border: 1px solid rgba(0, 214, 185, 0.25);
          border-radius: 16px;
          background: rgba(0, 214, 185, 0.06);
          color: rgba(255, 255, 255, 0.88);
          padding: 12px 16px;
          font-weight: 700;
          font-size: 14px;
          cursor: pointer;
          transition: background 0.15s, border-color 0.15s;
        }

        .feishu-button:hover:not(:disabled) {
          background: rgba(0, 214, 185, 0.12);
          border-color: rgba(0, 214, 185, 0.4);
        }

        .feishu-button:disabled {
          opacity: 0.55;
          cursor: not-allowed;
        }

        @keyframes loginRise {
          from {
            opacity: 0;
            transform: translateY(12px) scale(0.985);
          }
          to {
            opacity: 1;
            transform: translateY(0) scale(1);
          }
        }

        @media (max-width: 640px) {
          .login-card {
            padding: 26px 18px;
            border-radius: 24px;
          }

          .login-title {
            font-size: 28px;
          }

          .auth-tabs {
            gap: 8px;
          }
        }
      `

function normalizeErrorMessage(message: string): string {
  const trimmed = message.trim()
  const match = trimmed.match(/^\[\d+\]\s*(.*)$/)
  if (match?.[1]) return match[1].trim() || trimmed
  return trimmed
}

const inputStyle: CSSProperties = {
  width: '100%',
  borderRadius: '14px',
  border: '1px solid rgba(255,255,255,0.1)',
  background: 'rgba(255,255,255,0.05)',
  color: 'white',
  padding: '12px 14px',
  outline: 'none',
}
