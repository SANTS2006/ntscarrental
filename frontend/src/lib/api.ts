import { gateHeaders } from './gate'
import { markBusy } from './busy'
// Single API client. All persistent data goes through the Django /api/v1/ backend.
// The access token is held in memory only. The refresh token is an httpOnly cookie that scripts cannot read:
// it restores the session after a page reload and renews the access token when it expires.
let accessToken: string | null = null
let tenantSlug: string | null = null
let renewing: Promise<unknown> | null = null

export const setAccessToken = (token: string | null) => {
  accessToken = token
}
export const getAccessToken = () => accessToken
export const setTenantSlug = (slug: string | null) => {
  tenantSlug = slug
}

export const SESSION_HEADERS = { 'X-Requested-With': 'rental-app', ...gateHeaders() }

/** Ask the server for a fresh access token using the cookie. Concurrent callers share one request, because
 *  each refresh token works only once. Resolves to null when not signed in. */
export function renewSession<T>(): Promise<T | null> {
  if (!renewing) {
    renewing = fetch('/api/v1/auth/session/refresh/', { method: 'POST', headers: SESSION_HEADERS })
      .then(async (res) => {
        if (res.status !== 200) {
          accessToken = null
          return null
        }
        const data = await res.json()
        accessToken = data.access
        return data
      })
      .catch(() => null)
      .finally(() => {
        renewing = null
      })
  }
  return renewing as Promise<T | null>
}

export class ApiError extends Error {
  status: number
  code: string
  details: unknown
  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
  }
}

async function send(path: string, init: RequestInit & { json?: unknown }): Promise<Response> {
  const headers = new Headers(init.headers)
  if (!(init.body instanceof FormData)) headers.set('Content-Type', 'application/json') // multipart sets its own
  for (const [k, v] of Object.entries(gateHeaders())) headers.set(k, v)
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  if (tenantSlug && !headers.has('X-Tenant-Slug')) headers.set('X-Tenant-Slug', tenantSlug)
  const body = init.json !== undefined ? JSON.stringify(init.json) : init.body
  return fetch(`/api/v1${path}`, { ...init, headers, body })
}

/** Send, and if the access token has expired renew it once and repeat the request. */
async function sendRenewing(path: string, init: RequestInit & { json?: unknown }): Promise<Response> {
  const res = await send(path, init)
  if (res.status === 401 && accessToken && !path.startsWith('/auth/login') && (await renewSession())) return send(path, init)
  return res
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const done = init.method && init.method !== 'GET' ? markBusy() : () => undefined
  try {
    return await request<T>(path, init)
  } finally {
    done()
  }
}

async function request<T>(path: string, init: RequestInit & { json?: unknown }): Promise<T> {
  const res = await sendRenewing(path, init)
  if (res.status === 204) return undefined as T
  const data = await res.json().catch(() => null)
  if (!res.ok) {
    const err = data?.error
    throw new ApiError(res.status, err?.code ?? 'error', err?.message ?? 'Request failed', err?.details)
  }
  return data as T
}

/** Authenticated file download (the token is in memory, so a plain link would not work). */
export async function downloadFile(path: string, filename: string): Promise<void> {
  const res = await sendRenewing(path, {})
  if (!res.ok) throw new ApiError(res.status, 'download_failed', 'The file could not be downloaded.')
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/** Turn an API error into readable text (field names with their messages, never raw JSON). */
export function errorText(e: unknown): string {
  if (!(e instanceof ApiError)) return 'Something went wrong. Please try again.'
  const flat = (v: unknown, label = ''): string[] => {
    if (v === null || v === undefined) return []
    if (typeof v === 'string') return [label ? `${label}: ${v}` : v]
    if (Array.isArray(v)) return v.flatMap((x) => flat(x, label))
    if (typeof v === 'object')
      return Object.entries(v).flatMap(([k, x]) => flat(x, ['detail', 'non_field_errors'].includes(k) ? label : k.replace(/_/g, ' ')))
    return []
  }
  const lines = flat(e.details)
  return lines.length ? lines.join(' ') : e.message
}
