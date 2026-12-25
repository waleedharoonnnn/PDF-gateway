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

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(BASE + path, {
      ...init,
      headers: { Accept: 'application/json', ...init.headers },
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
    throw new ApiError(response.status, code, message)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export function scanPath(id: string): string {
  return '/scans/' + encodeURIComponent(id)
}

export const api = {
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
  }
  return 'Something went wrong. Try again.'
}
