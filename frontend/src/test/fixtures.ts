// Test data built from the generated API types. Harmless, made-up content only.
import { vi } from 'vitest'
import type {
  Finding,
  PageExtraction,
  PageSummary,
  PageText,
  SafeTextPage,
  ScanDetail,
  ScanListItem,
} from '../api/schema'

export const SCAN_ID = '11111111-2222-4333-8444-555555555555'

export function page(n: number, extra: Partial<PageSummary> = {}): PageSummary {
  return {
    page: n,
    differences: 0,
    ocr_mean_conf: 95,
    low_confidence: false,
    compare_limit: false,
    extractor_errors: [],
    static_findings: [],
    check_errors: [],
    cross_check: 'checked',
    unchecked_boxes: [],
    note: null,
    actualtext_unchecked: 0,
    ...extra,
  }
}

export function finding(id: string, pages: number[], extra: Partial<Finding> = {}): Finding {
  return {
    id,
    type: 'changed_text',
    severity: 'high',
    pages,
    boxes: pages.map((p) => ({ page: p, box: { x0: 100, y0: 200, x1: 200, y1: 212 } })),
    page_text: '100',
    file_text: '900',
    extractors: ['pypdfium2'],
    title: `Title ${id}`,
    explanation: `How ${id}`,
    signals: [],
    ...extra,
  }
}

export function safe(n: number, text = `Text of page ${n}`, extra: Partial<SafeTextPage> = {}): SafeTextPage {
  return { page: n, text, uncertain: 0, hard_to_see: 0, cross_checked: true, ...extra }
}

export function scan(extra: Partial<ScanDetail> = {}): ScanDetail {
  return {
    id: SCAN_ID,
    file_name: 'quarterly-report.pdf',
    size_bytes: 12345,
    created_at: '2026-12-25T10:00:00Z',
    finished_at: '2026-12-25T10:01:00Z',
    status: 'done',
    step: 'done',
    pages_done: 1,
    pages_total: 1,
    verdict: 'passed',
    reasons: [],
    rejected: null,
    page_count: 1,
    differences: 0,
    pages_affected: 0,
    findings: [],
    pages: [page(1)],
    safe_text: [safe(1)],
    error: null,
    files: 'available',
    files_expire_at: '2026-12-26T10:00:00Z',
    ...extra,
  }
}

/** The 12-page report from the design: 3 differences on pages 4 and 9. */
export function twelvePageScan(extra: Partial<ScanDetail> = {}): ScanDetail {
  const findings = [
    finding('f1', [4], { type: 'extra_text', title: 'An extra line flips the answer to ACCEPT' }),
    finding('f2', [4], { title: 'The total jumps from 100 to 900' }),
    finding('f3', [9], { title: 'APPROVED turns into DECLINED' }),
  ]
  return scan({
    verdict: 'needs_review',
    reasons: ['differences'],
    page_count: 12,
    pages_total: 12,
    pages_done: 12,
    differences: 3,
    pages_affected: 2,
    findings,
    pages: Array.from({ length: 12 }, (_, i) =>
      page(i + 1, { differences: i + 1 === 4 ? 2 : i + 1 === 9 ? 1 : 0 }),
    ),
    safe_text: Array.from({ length: 12 }, (_, i) => safe(i + 1)),
    ...extra,
  })
}

export function listItem(extra: Partial<ScanListItem> = {}): ScanListItem {
  return {
    id: SCAN_ID,
    file_name: 'quarterly-report.pdf',
    created_at: '2026-12-25T10:00:00Z',
    status: 'done',
    verdict: 'needs_review',
    differences: 3,
    pages_affected: 2,
    page_count: 12,
    ...extra,
  }
}

export function extraction(words: [string, number, number, number, number][] | null, text?: string): PageExtraction {
  return {
    page: 1,
    extractor: 'pypdfium2',
    text: text ?? (words ?? []).map((w) => w[0]).join(' '),
    words: words ? words.map(([t, x0, y0, x1, y1]) => ({ text: t, bbox: { x0, y0, x1, y1 } })) : null,
    error: null,
  }
}

export function pageText(n: number, extractions: PageExtraction[]): PageText {
  return {
    page: n,
    width_pt: 612,
    height_pt: 792,
    rotation: 0,
    image_width_px: 1200,
    image_height_px: 1553,
    extractions: extractions.map((e) => ({ ...e, page: n })),
  }
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

export function apiError(status: number, code: string): Response {
  return json({ error: { code, message: 'Fixed message.' } }, status)
}

type Handler = (url: URL, init?: RequestInit) => Response | Promise<Response>
export type Routes = Record<string, Handler | object>

/** A fake API: keys are "METHOD /path" without the /api prefix. Unknown routes answer 404. */
export const GUEST = { kind: 'guest', email: null, via: 'cookie' }

/** Mocks fetch. Signed in as a guest unless ``GET /auth/me`` is given. */
export function mockApi(given: Routes) {
  const routes: Routes = { 'GET /auth/me': GUEST, ...given }
  const calls: string[] = []
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    const key = `${init?.method ?? 'GET'} ${url.pathname.replace(/^\/api/, '')}`
    calls.push(key)
    const route = routes[key]
    if (route === undefined) return apiError(404, 'not_found')
    return typeof route === 'function' ? (route as Handler)(url, init) : json(route)
  })
  vi.stubGlobal('fetch', fn)
  return { fn, calls }
}

export const LIMITS = { max_file_mb: 10, max_file_bytes: 10 * 1024 * 1024, max_pages: 30, file_retention_hours: 24 }
