import { useCallback, useEffect, useState } from 'react'
import { ApiError, api } from './client'
import type { Limits, PageText, ScanDetail, ScanListItem } from './schema'

/** How often a running check is asked for progress. Nothing is asked when nothing runs,
 * so the database can sleep (docs/project-context.md section 12). */
export const POLL_MS = 2000

export function isRunning(scan: Pick<ScanDetail, 'status'> | null | undefined): boolean {
  return scan?.status === 'queued' || scan?.status === 'checking'
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}

export interface ScanState {
  scan: ScanDetail | null
  error: unknown // set when the scan could not be loaded at all, or no longer exists
  reload: () => void
}

interface Polled {
  id: string | null
  scan: ScanDetail | null
  error: unknown
  failures: number // transient failures in a row while the check runs
}

function transient(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.status >= 500)
}

/**
 * Loads a scan and keeps asking for it while it runs. Stops when it is done or failed,
 * and pauses while the tab is hidden. A lost connection during a check is retried with a
 * growing delay; a missing scan, or a first load that fails, stops until reload().
 * ``initial`` skips the first request when the upload already returned the scan.
 */
export function useScan(id: string | null, initial?: ScanDetail | null): ScanState {
  const fresh = (forId: string | null): Polled => ({
    id: forId,
    scan: initial && initial.id === forId ? initial : null,
    error: null,
    failures: 0,
  })
  const [state, setState] = useState<Polled>(() => fresh(id))
  const [attempt, setAttempt] = useState(0)
  const [visible, setVisible] = useState(() => document.visibilityState !== 'hidden')

  useEffect(() => {
    const onChange = () => setVisible(document.visibilityState !== 'hidden')
    document.addEventListener('visibilitychange', onChange)
    return () => document.removeEventListener('visibilitychange', onChange)
  }, [])

  // A new id starts from nothing (or from the upload's answer).
  let current = state
  if (state.id !== id) {
    current = fresh(id)
    setState(current)
  }

  const { scan, error, failures } = current
  const stopped = error !== null && !(scan !== null && transient(error))
  const polling = id !== null && visible && !stopped && (scan === null || isRunning(scan))

  useEffect(() => {
    if (!polling || id === null) return
    const controller = new AbortController()
    const first = scan === null && failures === 0
    const delay = first ? 0 : POLL_MS * Math.min(2 ** failures, 15)
    const timer = window.setTimeout(() => {
      api
        .getScan(id, controller.signal)
        .then((next) => setState({ id, scan: next, error: null, failures: 0 }))
        .catch((reason: unknown) => {
          if (isAbort(reason)) return
          setState((prev) =>
            prev.id === id ? { ...prev, error: reason, failures: prev.failures + 1 } : prev,
          )
        })
    }, delay)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
    // `scan` and `failures` change after every answer, which schedules the next one.
  }, [id, polling, scan, failures, attempt])

  const reload = useCallback(() => {
    setState((prev) => ({ ...prev, error: null, failures: 0 }))
    setAttempt((n) => n + 1)
  }, [])

  return { scan, error: stopped ? error : null, reload }
}

export function useRecentScans(refreshKey: unknown): {
  scans: ScanListItem[] | null
  error: unknown
} {
  const [scans, setScans] = useState<ScanListItem[] | null>(null)
  const [error, setError] = useState<unknown>(null)
  useEffect(() => {
    const controller = new AbortController()
    api
      .listScans(controller.signal)
      .then((list) => {
        setScans(list.scans)
        setError(null)
      })
      .catch((reason: unknown) => {
        if (!isAbort(reason)) setError(reason)
      })
    return () => controller.abort()
  }, [refreshKey])
  return { scans, error }
}

export function useLimits(): Limits | null {
  const [limits, setLimits] = useState<Limits | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    api
      .limits(controller.signal)
      .then(setLimits)
      .catch(() => {
        // The hint stays empty; the server checks the limits anyway.
      })
    return () => controller.abort()
  }, [])
  return limits
}

// What the file says, per page. Kept for the session so going back to a page is instant;
// only the pages someone opens are fetched.
const pageTextCache = new Map<string, PageText>()
const PAGE_TEXT_CACHE_MAX = 60

export function clearPageTextCache(): void {
  pageTextCache.clear()
}

export function usePageText(
  scanId: string,
  page: number,
  enabled: boolean,
): { text: PageText | null; error: unknown } {
  const key = `${scanId}/${page}`
  const [state, setState] = useState<{ key: string; text: PageText | null; error: unknown }>({
    key: '',
    text: null,
    error: null,
  })
  const cached = pageTextCache.get(key) ?? null

  useEffect(() => {
    if (!enabled || pageTextCache.has(key)) return
    const controller = new AbortController()
    api
      .pageText(scanId, page, controller.signal)
      .then((text) => {
        if (pageTextCache.size >= PAGE_TEXT_CACHE_MAX) {
          const oldest = pageTextCache.keys().next().value
          if (oldest !== undefined) pageTextCache.delete(oldest)
        }
        pageTextCache.set(key, text)
        if (!controller.signal.aborted) setState({ key, text, error: null })
      })
      .catch((reason: unknown) => {
        if (!isAbort(reason) && !controller.signal.aborted) setState({ key, text: null, error: reason })
      })
    return () => controller.abort()
  }, [scanId, page, key, enabled])

  if (cached) return { text: cached, error: null }
  if (state.key === key) return { text: state.text, error: state.error }
  return { text: null, error: null }
}
