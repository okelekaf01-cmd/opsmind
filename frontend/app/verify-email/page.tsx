'use client'

import { useEffect, useState, Suspense } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { verifyEmail } from '@/lib/api'
import { setToken } from '@/lib/auth'

type State = 'verifying' | 'success' | 'error'

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={<VerifyingSpinner />}>
      <VerifyEmailContent />
    </Suspense>
  )
}

function VerifyingSpinner() {
  return (
    <div style={{
      minHeight: '100%',
      display: 'grid',
      placeItems: 'center',
      padding: '32px 20px',
      background: 'radial-gradient(circle at top, rgba(164,112,53,0.16), transparent 28%), linear-gradient(180deg, #181410 0%, #0e0b09 100%)',
    }}>
      <div style={{
        width: '48px', height: '48px', borderRadius: '999px',
        border: '3px solid rgba(247,204,143,0.3)',
        borderTopColor: '#f7cc8f',
        animation: 'spin 0.8s linear infinite',
      }} />
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  )
}

function VerifyEmailContent() {
  const router = useRouter()
  const searchParams = useSearchParams()
  const [state, setState] = useState<State>('verifying')
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    const token = searchParams.get('token')
    if (!token) {
      setState('error')
      setErrorMessage('验证链接无效，缺少 token 参数')
      return
    }

    let cancelled = false
    verifyEmail(token)
      .then(response => {
        if (cancelled) return
        setToken(response.access_token)
        setState('success')
        setTimeout(() => router.replace('/chat'), 1800)
      })
      .catch(err => {
        if (cancelled) return
        setState('error')
        setErrorMessage(
          err instanceof Error ? err.message : '验证失败，链接可能已过期或已使用'
        )
      })

    return () => { cancelled = true }
  }, [searchParams, router])

  return (
    <div style={{
      minHeight: '100%',
      display: 'grid',
      placeItems: 'center',
      padding: '32px 20px',
      background: 'radial-gradient(circle at top, rgba(164,112,53,0.16), transparent 28%), linear-gradient(180deg, #181410 0%, #0e0b09 100%)',
    }}>
      <div style={{
        width: '100%',
        maxWidth: '400px',
        borderRadius: '28px',
        border: '1px solid rgba(255,255,255,0.08)',
        background: 'rgba(20,16,12,0.92)',
        boxShadow: '0 24px 80px rgba(0,0,0,0.28)',
        padding: '40px 32px',
        color: 'white',
        textAlign: 'center',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: '16px',
      }}>
        {state === 'verifying' && (
          <>
            <div style={{
              width: '48px', height: '48px', borderRadius: '999px',
              border: '3px solid rgba(247,204,143,0.3)',
              borderTopColor: '#f7cc8f',
              animation: 'spin 0.8s linear infinite',
            }} />
            <p style={{ margin: 0, color: 'rgba(255,255,255,0.6)', fontSize: '14px' }}>正在验证邮箱…</p>
          </>
        )}

        {state === 'success' && (
          <>
            <div style={{
              width: '56px', height: '56px', borderRadius: '999px',
              background: 'rgba(52,211,153,0.12)',
              border: '1px solid rgba(52,211,153,0.25)',
              display: 'grid', placeItems: 'center', fontSize: '24px',
            }}>✓</div>
            <div>
              <h2 style={{ margin: '0 0 8px', fontSize: '20px', letterSpacing: '-0.03em' }}>验证成功</h2>
              <p style={{ margin: 0, color: 'rgba(255,255,255,0.55)', fontSize: '14px' }}>正在跳转到工作台…</p>
            </div>
          </>
        )}

        {state === 'error' && (
          <>
            <div style={{
              width: '56px', height: '56px', borderRadius: '999px',
              background: 'rgba(248,113,113,0.1)',
              border: '1px solid rgba(248,113,113,0.25)',
              display: 'grid', placeItems: 'center', fontSize: '22px',
            }}>✕</div>
            <div>
              <h2 style={{ margin: '0 0 8px', fontSize: '20px', letterSpacing: '-0.03em' }}>验证失败</h2>
              <p style={{ margin: 0, color: 'rgba(255,255,255,0.55)', fontSize: '13px', lineHeight: 1.6 }}>
                {errorMessage}
              </p>
            </div>
            <button
              onClick={() => router.replace('/login')}
              style={{
                marginTop: '4px',
                border: '1px solid rgba(255,255,255,0.08)',
                borderRadius: '14px',
                background: 'rgba(255,255,255,0.03)',
                color: 'rgba(255,255,255,0.82)',
                padding: '11px 20px',
                fontWeight: 700,
                fontSize: '14px',
                cursor: 'pointer',
              }}
            >
              返回登录
            </button>
          </>
        )}
      </div>

      <style jsx global>{`
        @keyframes spin {
          to { transform: rotate(360deg); }
        }
      `}</style>
    </div>
  )
}
