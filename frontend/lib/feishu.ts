/**
 * 飞书工作台 H5 环境检测与静默登录。
 *
 * 在飞书客户端内打开时，UA 包含 Lark/Feishu 或 window.h5sdk 存在。
 * 静默登录流程：requestAuthCode → POST /api/auth/feishu/token → JWT。
 */

declare global {
  interface Window {
    h5sdk?: {
      ready?: (fn: () => void) => void
      error?: (fn: (info: unknown) => void) => void
      requestAuthCode: (params: {
        appId: string
        success: (res: { code: string }) => void
        fail: (err: unknown) => void
      }) => void
    }
    lark?: {
      ready?: (fn: () => void) => void
      requestAuthCode: (params: {
        appId: string
        success: (res: { code: string }) => void
        fail: (err: unknown) => void
      }) => void
    }
  }
}

export function isFeishuEnv(): boolean {
  if (typeof window === 'undefined') return false
  const ua = navigator.userAgent
  return (
    ua.includes('Lark') ||
    ua.includes('Feishu') ||
    typeof window.h5sdk !== 'undefined'
  )
}

async function _getFeishuAppId(): Promise<string> {
  const res = await fetch('/api/auth/feishu/jsconfig')
  if (!res.ok) throw new Error('飞书配置获取失败')
  const data = await res.json()
  return data.app_id as string
}

function _requestCode(appId: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const sdk = window.h5sdk ?? window.lark
    if (!sdk) {
      reject(new Error('飞书 JS-SDK 未加载'))
      return
    }
    const doRequest = () =>
      sdk.requestAuthCode({
        appId,
        success: (res) => resolve(res.code),
        fail: (err) => reject(new Error(String(err))),
      })
    if (typeof sdk.ready === 'function') {
      sdk.ready(doRequest)
    } else {
      doRequest()
    }
  })
}

/**
 * 在飞书环境内完成静默登录，返回 JWT access_token。
 * 调用方负责将 token 存入 localStorage 并跳转。
 */
export async function feishuAutoLogin(): Promise<string> {
  const appId = await _getFeishuAppId()
  const code = await _requestCode(appId)

  const res = await fetch('/api/auth/feishu/token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error((err as { detail?: string }).detail || '飞书登录失败')
  }
  const payload = await res.json()
  return payload.access_token as string
}
