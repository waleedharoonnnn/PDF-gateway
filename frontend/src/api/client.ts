// Typed calls to the PDF Gateway API. Types come from schema.ts, generated from the
// backend's OpenAPI schema (`npm run api:types`).
import type { ErrorResponse, Limits, PageText, ScanDetail, ScanList } from './schema'

// Development: Vite forwards /api to the backend. A deployed build sets VITE_API_BASE.
const BASE = String(import.meta.env.VITE_API_BASE ?? '/api').replace(/\/+$/, '')

export class ApiError extends Error {
  readonly status: number // 0 when the server could not be reached
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  if (typeof body !== 'object' || body === null || !('error' in body)) return false
  const error = (body as { error: unknown }).error
  return typeof error === 'object' && error !== null && 'code' in error
}

/** Sent when the API says nobody is signed in: the app shows the login screen. */
export const SIGNED_OUT_EVENT = 'pdfgateway:signed-out'

const CSRF_COOKIE = 'gw_csrf'
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS'])

/** The session's CSRF token, which the API sets in a readable cookie at login. */
export function csrfToken(): string | null {
  for (const part of document.cookie.split(';')) {
    const [name, ...rest] = part.trim().split('=')
    if (name === CSRF_COOKIE) return decodeURIComponent(rest.join('='))
  }
  return null
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  const method = (init.method ?? 'GET').toUpperCase()
  const csrf = SAFE.has(method) ? null : csrfToken()
  try {
    response = await fetch(BASE + path, {
      ...init,
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
        ...init.headers,
      },
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'network', 'The server could not be reached.')
  }
  if (!response.ok) {
    let code = 'http_' + response.status
    let message = 'The request failed.'
    try {
      const body: unknown = await response.json()
      if (isErrorResponse(body)) {
        code = body.error.code
        message = body.error.message
      }
    } catch {
      // Not JSON (a proxy error page, for example): keep the generic code.
    }
    if (response.status === 401 && code === 'not_signed_in' && !path.startsWith('/auth/me')) {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
    }
    throw new ApiError(response.status, code, message)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function scanPath(id: string): string {
  return '/scans/' + encodeURIComponent(id)
}

export interface Me {
  kind: 'guest' | 'user'
  email: string | null
  via: 'cookie' | 'api_key'
}

function jsonBody(body: unknown): RequestInit {
  return { method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } }
}

export const api = {
  me: (signal?: AbortSignal) => request<Me>('/auth/me', { signal }),

  continueAsGuest: () => request<Me>('/auth/guest', { method: 'POST' }),

  signUp: (email: string, password: string) => request<Me>('/auth/signup', jsonBody({ email, password })),

  logIn: (email: string, password: string) => request<Me>('/auth/login', jsonBody({ email, password })),

  logOut: () => request<void>('/auth/logout', { method: 'POST' }),

  limits: (signal?: AbortSignal) => request<Limits>('/limits', { signal }),

  listScans: (signal?: AbortSignal) => request<ScanList>('/scans', { signal }),

  getScan: (id: string, signal?: AbortSignal) => request<ScanDetail>(scanPath(id), { signal }),

  createScan: (file: File) => {
    const body = new FormData()
    body.append('file', file, file.name)
    return request<ScanDetail>('/scans', { method: 'POST', body })
  },

  createSampleScan: () => request<ScanDetail>('/scans/sample', { method: 'POST' }),

  pageText: (id: string, page: number, signal?: AbortSignal) =>
    request<PageText>(`${scanPath(id)}/pages/${page}/text`, { signal }),

  pageImageUrl: (id: string, page: number) => `${BASE}${scanPath(id)}/pages/${page}`,
}

/** Fixed wording for an API error, for the hint line or a notice. Never document text. */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0 || error.status >= 500) return 'We couldn’t reach the checker. Try again.'
    if (error.status === 413) return 'This file is too large to check.'
    if (error.status === 404) return 'This check does not exist or was deleted.'
    // The API's own fixed wording: "try again tomorrow", "wait for your current check",
    // a wrong login. Never document text.
    if (error.status === 429 || error.status === 401 || error.status === 409 || error.status === 422) {
      return error.message
    }
    if (error.status === 403) return 'Reload the page and try again.'
  }
  return 'Something went wrong. Try again.'
}
