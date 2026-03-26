'use client'

import { useEffect, useState, type CSSProperties } from 'react'
import { useRouter } from 'next/navigation'
import { Eye, EyeOff } from 'lucide-react'
import { login } from '@/lib/api'
import { isAuthenticated, setToken } from '@/lib/auth'

export default function LoginPage() {
  const router = useRouter()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (isAuthenticated()) {
      router.replace('/chat')
    }
  }, [router])

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setLoading(true)
    setError(null)
    try {
      const result = await login(email, password)
      setToken(result.access_token)
      router.replace('/')
    } catch {
      setError('邮箱或密码错误')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div
      style={{
        minHeight: '100%',
        display: 'grid',
        placeItems: 'center',
        padding: '32px 20px',
        background:
          'radial-gradient(circle at top, rgba(164,112,53,0.18), transparent 26%), linear-gradient(180deg, #181410 0%, #0e0b09 100%)',
      }}
    >
      <form
        onSubmit={handleSubmit}
        style={{
          width: '100%',
          maxWidth: '420px',
          borderRadius: '28px',
          border: '1px solid rgba(255,255,255,0.08)',
          background: 'rgba(20,16,12,0.92)',
          boxShadow: '0 24px 80px rgba(0,0,0,0.28)',
          padding: '32px 28px',
          color: 'white',
          display: 'flex',
          flexDirection: 'column',
          gap: '18px',
        }}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <div style={{ fontSize: '13px', letterSpacing: '0.16em', color: 'rgba(255,255,255,0.54)' }}>
            OPSMIND
          </div>
          <h1 style={{ margin: 0, fontSize: '32px', lineHeight: 1.08, letterSpacing: '-0.04em' }}>
            登录智能工作台
          </h1>
          <p style={{ margin: 0, color: 'rgba(255,255,255,0.68)', fontSize: '14px', lineHeight: 1.7 }}>
            使用邮箱与密码进入聊天工作台、数据源、知识库和设置模块。
          </p>
        </div>

        <label style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <span style={{ fontSize: '13px', color: 'rgba(255,255,255,0.72)' }}>邮箱</span>
          <input
            type="email"
            value={email}
            onChange={event => setEmail(event.target.value)}
            placeholder="admin@opsmind.local"
            style={inputStyle}
            required
          />
        </label>

        <label style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          <span style={{ fontSize: '13px', color: 'rgba(255,255,255,0.72)' }}>密码</span>
          <div style={{ position: 'relative' }}>
            <input
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={event => setPassword(event.target.value)}
              placeholder="输入登录密码"
              style={{ ...inputStyle, paddingRight: '44px' }}
              required
            />
            <button
              type="button"
              onClick={() => setShowPassword(value => !value)}
              style={{
                position: 'absolute',
                top: '50%',
                right: '12px',
                transform: 'translateY(-50%)',
                border: 'none',
                background: 'transparent',
                color: 'rgba(255,255,255,0.58)',
                cursor: 'pointer',
                padding: 0,
                display: 'grid',
                placeItems: 'center',
              }}
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </label>

        {error && (
          <div
            style={{
              borderRadius: '16px',
              border: '1px solid rgba(248,113,113,0.35)',
              background: 'rgba(248,113,113,0.08)',
              padding: '12px 14px',
              color: '#fca5a5',
              fontSize: '13px',
            }}
          >
            {error}
          </div>
        )}

        <button
          type="submit"
          disabled={loading}
          style={{
            border: 'none',
            borderRadius: '16px',
            padding: '14px 16px',
            background: 'linear-gradient(135deg, #d8a05c 0%, #a86a2d 100%)',
            color: '#1f150d',
            fontWeight: 700,
            fontSize: '15px',
            cursor: loading ? 'wait' : 'pointer',
          }}
        >
          {loading ? '登录中...' : '登录'}
        </button>
      </form>
    </div>
  )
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
