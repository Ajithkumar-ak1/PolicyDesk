export const BASE = import.meta.env.VITE_API_URL ?? '/api'

const CSRF_COOKIE_NAME = 'pd_csrf_token'
const CSRF_HEADER_NAME = 'X-CSRF-Token'
const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])
const NO_REFRESH_PATHS = new Set([
  '/auth/login',
  '/auth/register',
  '/auth/refresh',
  '/auth/logout',
  '/auth/logout-all',
  '/auth/password-reset/request',
  '/auth/password-reset/confirm',
])

export function getCsrfToken(): string | null {
  if (typeof document === 'undefined') return null
  const prefix = `${CSRF_COOKIE_NAME}=`
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim()
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length))
    }
  }
  return null
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

type Opts = { method?: string; body?: unknown; form?: FormData; blob?: boolean }

async function send(path: string, o: Opts): Promise<Response> {
  const method = (o.method ?? 'GET').toUpperCase()
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (o.body !== undefined) headers['Content-Type'] = 'application/json'
  if (UNSAFE_METHODS.has(method)) {
    const csrf = getCsrfToken()
    if (csrf) headers[CSRF_HEADER_NAME] = csrf
  }
  return fetch(BASE + path, {
    method,
    credentials: 'include',
    headers,
    body: o.form ?? (o.body !== undefined ? JSON.stringify(o.body) : undefined),
  })
}

let refreshing: Promise<boolean> | null = null
async function tryRefresh(): Promise<boolean> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const csrf = getCsrfToken()
  if (csrf) headers[CSRF_HEADER_NAME] = csrf
  refreshing ??= fetch(BASE + '/auth/refresh', {
    method: 'POST',
    credentials: 'include',
    headers,
  }).then((res) => res.ok).catch(() => false).finally(() => { refreshing = null })
  return refreshing
}

export async function api<T = unknown>(path: string, o: Opts = {}): Promise<T> {
  let res = await send(path, o)
  if (res.status === 401 && !NO_REFRESH_PATHS.has(path) && (await tryRefresh())) {
    res = await send(path, o)
  }
  if (!res.ok) {
    let msg = res.statusText
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : j.message ?? msg } catch { /* not json */ }
    if (res.status === 401) { window.dispatchEvent(new Event('pd:signed-out')) }
    throw new ApiError(res.status, msg)
  }
  if (o.blob) return (await res.blob()) as T
  if (res.status === 204) return undefined as T
  return res.json()
}

/** Opens a cited PDF at a given page. The file endpoint needs auth cookies, so we fetch it as a blob. */
export async function openDocument(id: string, page?: number) {
  const blob = await api<Blob>(`/documents/${id}/file`, { blob: true })
  window.open(URL.createObjectURL(blob) + (page ? `#page=${page}` : ''), '_blank', 'noopener')
}
