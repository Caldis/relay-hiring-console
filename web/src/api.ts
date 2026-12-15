export type Actor = 'editor' | 'reviewer'

let token = ''

async function request(path: string, init: RequestInit = {}, authenticated = true) {
  const headers = new Headers(init.headers)
  if (authenticated && token) headers.set('Authorization', 'Bearer ' + token)
  if (init.body) headers.set('Content-Type', 'application/json')
  const response = await fetch('/api/v1' + path, { ...init, headers, redirect: 'error', cache: 'no-store' })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    const reason = body?.message || body?.detail
    throw new Error(typeof reason === 'string' ? reason : '请求失败 (' + response.status + ')')
  }
  return response
}

export async function login(user: Actor): Promise<void> {
  const response = await request('/mock/login', { method: 'POST', body: JSON.stringify({ user }) }, false)
  const session = await response.json()
  if (session.user !== user || typeof session.token !== 'string' || !session.token) {
    throw new Error('演示身份校验失败，请重试')
  }
  token = session.token
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await request(path, init)
  return response.json()
}

export async function download(path: string, name: string): Promise<void> {
  const response = await request(path)
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
