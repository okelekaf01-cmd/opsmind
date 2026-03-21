'use client'

import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
  fallback?: ReactNode
}

interface State {
  hasError: boolean
  message:  string
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(err: Error): State {
    return { hasError: true, message: err.message }
  }

  componentDidCatch(err: Error, info: ErrorInfo) {
    console.error('[ErrorBoundary]', err, info.componentStack)
  }

  render() {
    if (!this.state.hasError) return this.props.children

    if (this.props.fallback) return this.props.fallback

    return (
      <div style={{
        display:        'flex',
        flexDirection:  'column',
        alignItems:     'center',
        justifyContent: 'center',
        height:         '100vh',
        gap:            '16px',
        background:     'var(--bg)',
        color:          'var(--text)',
        padding:        '24px',
        textAlign:      'center',
      }}>
        <span style={{ fontSize: '40px' }}>⚠</span>
        <p style={{ fontSize: '16px', fontWeight: 600, color: 'var(--text)' }}>
          页面出现了一个错误
        </p>
        <p style={{ fontSize: '13px', color: 'var(--text-muted)', maxWidth: '480px' }}>
          {this.state.message || '未知错误，请刷新页面重试'}
        </p>
        <button
          onClick={() => this.setState({ hasError: false, message: '' })}
          style={{
            marginTop:    '8px',
            padding:      '8px 20px',
            borderRadius: 'var(--radius)',
            background:   'var(--brand)',
            border:       'none',
            color:        '#fff',
            fontSize:     '14px',
            cursor:       'pointer',
          }}
        >
          重试
        </button>
      </div>
    )
  }
}
