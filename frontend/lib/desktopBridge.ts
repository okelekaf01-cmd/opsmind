'use client'

export type DesktopHostDetail = {
  error?: unknown
  recentOutput?: unknown
  backend?: unknown
  frontend?: unknown
}

export interface DesktopHostStatus {
  phase?: 'idle' | 'starting' | 'ready' | 'failed'
  message?: string
  detail?: DesktopHostDetail | null
}

export interface OpsMindDesktopBridge {
  getStatus: () => DesktopHostStatus | Promise<DesktopHostStatus>
  onStatus: (listener: (status: DesktopHostStatus) => void) => (() => void) | void
  retry: () => void | Promise<void>
  setTaskRunning: (running: boolean) => void
  /** Invoked after the host accepts “stop and quit”, before it stops owned services. */
  onPrepareQuit?: (listener: () => void | Promise<void>) => (() => void) | void
}

declare global {
  interface Window {
    opsmindDesktop?: OpsMindDesktopBridge
  }
}

export function getDesktopBridge(): OpsMindDesktopBridge | null {
  if (typeof window === 'undefined') return null
  return window.opsmindDesktop ?? null
}
