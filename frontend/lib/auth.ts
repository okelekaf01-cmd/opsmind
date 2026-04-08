'use client'

const TOKEN_KEY = 'opsmind_token'
const DEFAULT_AUTH_HOME = '/chat'

export type WorkbenchHome = 'chat' | 'knowledge' | 'settings'

export function getToken(): string | null {
  if (typeof window === 'undefined') return null
  const token = window.localStorage.getItem(TOKEN_KEY)
  return token?.trim() || null
}

export function setToken(token: string): void {
  if (typeof window === 'undefined') return
  const normalized = String(token || '').trim()
  if (!normalized) {
    window.localStorage.removeItem(TOKEN_KEY)
    return
  }
  window.localStorage.setItem(TOKEN_KEY, normalized)
}

export function clearToken(): void {
  if (typeof window === 'undefined') return
  window.localStorage.removeItem(TOKEN_KEY)
}

export function isAuthenticated(): boolean {
  const token = getToken()
  if (!token) return false
  const parts = token.split('.')
  return parts.length === 3 && parts.every(part => part.length > 0)
}

export function getWorkbenchHomePath(defaultHome?: string | null): string {
  if (defaultHome === 'knowledge') return '/knowledge'
  if (defaultHome === 'settings') return '/settings'
  return DEFAULT_AUTH_HOME
}

export function sanitizeNextPath(path?: string | null): string | null {
  const normalized = String(path || '').trim()
  if (!normalized) return null
  if (!normalized.startsWith('/')) return null
  if (normalized.startsWith('//')) return null
  if (normalized.startsWith('/login')) return null
  return normalized
}

export function buildLoginRedirectPath(nextPath?: string | null): string {
  const safeNextPath = sanitizeNextPath(nextPath)
  if (!safeNextPath) return '/login'
  return `/login?next=${encodeURIComponent(safeNextPath)}`
}
