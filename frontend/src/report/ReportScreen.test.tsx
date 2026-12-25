import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ScanDetail } from '../api/schema'
import {
  SCAN_ID,
  apiError,
  extraction,
  finding,
  mockApi,
  page,
  pageText,
  safe,
  scan,
  twelvePageScan,
} from '../test/fixtures'
import { ReportScreen } from './ReportScreen'

const SCAN = `GET /scans/${SCAN_ID}`
const words = extraction([
  ['Total', 50, 200, 90, 212],
  ['900.00', 100, 200, 200, 212],
])

function textRoutes(count: number) {
  const routes: Record<string, object> = {}
  for (let n = 1; n <= count; n++) routes[`${SCAN}/pages/${n}/text`] = pageText(n, [words])
  return routes
}

function show(detail: ScanDetail, extra: Record<string, object | (() => Response)> = {}) {
  const api = mockApi({ [SCAN]: detail, ...textRoutes(detail.pages.length), ...extra })
  render(<ReportScreen id={SCAN_ID} />)
  return api
}

const pageButtons = () => within(screen.getByRole('navigation', { name: 'Pages' })).queryAllByRole('button', { name: /^Page \d+/ })

describe('report: differences', () => {
  it('answers first, with the whole-file summary', async () => {
    show(twelvePageScan())
    expect(await screen.findByRole('heading', { level: 1, name: 'Don’t send this file to an AI yet' })).toBeInTheDocument()
    expect(screen.getByText('quarterly-report.pdf has 3 differences on 2 of its 12 pages.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Check another file' })).toHaveAttribute('href', '#/')
  })

  it('opens the first difference, with page buttons that say everything', async () => {
    show(twelvePageScan())
    expect(await screen.findByRole('heading', { name: 'Page 4 of 12' })).toBeInTheDocument()
    const buttons = pageButtons()
    expect(buttons).toHaveLength(12)
    expect(screen.getByRole('button', { name: 'Page 4, 2 differences' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('button', { name: 'Page 9, 1 difference' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Page 1, matches' })).toHaveTextContent('1OK')
    expect(screen.getByRole('button', { name: /The total jumps|An extra line/, pressed: true })).toBeInTheDocument()
  })

  it('groups the differences by page and says the rest match', async () => {
    show(twelvePageScan())
    const list = await screen.findByRole('region', { name: 'What’s different' })
    const groups = within(list).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)
    expect(groups).toEqual(['Page 4', 'Page 9'])
    expect(within(list).getByText('The other 10 pages match.')).toBeInTheDocument()
  })

  it('Previous and Next go through every difference and wrap around', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    await screen.findByRole('heading', { name: 'Page 4 of 12' })
    const selected = () => screen.getByRole('button', { pressed: true, name: /Title|turns|jumps|extra/ })
    expect(selected()).toHaveTextContent('An extra line flips the answer to ACCEPT')
    await user.click(screen.getByRole('button', { name: 'Next difference' }))
    expect(selected()).toHaveTextContent('The total jumps from 100 to 900')
    await user.click(screen.getByRole('button', { name: 'Next difference' }))
    expect(selected()).toHaveTextContent('APPROVED turns into DECLINED')
    expect(screen.getByRole('heading', { name: 'Page 9 of 12' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Next difference' }))
    expect(selected()).toHaveTextContent('An extra line flips the answer to ACCEPT')
    await user.click(screen.getByRole('button', { name: 'Previous difference' }))
    expect(screen.getByRole('heading', { name: 'Page 9 of 12' })).toBeInTheDocument()
  })

  it('clicking a difference opens its page and resets the slider to 36', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    const slider = await screen.findByRole('slider', { name: 'Slide to look underneath' })
    await user.click(screen.getByRole('button', { name: 'File only' }))
    expect(slider).toHaveValue('0')
    await user.click(screen.getByRole('button', { name: /APPROVED turns into DECLINED/ }))
    expect(screen.getByRole('heading', { name: 'Page 9 of 12' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /APPROVED turns into DECLINED/ })).toHaveAttribute('aria-pressed', 'true')
    expect(slider).toHaveValue('36')
  })

  it('the filter shows only pages with differences', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    await screen.findByRole('heading', { name: 'Page 4 of 12' })
    const filter = screen.getByRole('button', { name: 'Only pages with differences' })
    await user.click(filter)
    expect(filter).toHaveAttribute('aria-pressed', 'true')
    expect(filter).toHaveTextContent('Show all pages')
    expect(pageButtons().map((b) => b.getAttribute('aria-label'))).toEqual(['Page 4, 2 differences', 'Page 9, 1 difference'])
    await user.click(filter)
    expect(pageButtons()).toHaveLength(12)
  })

  it('a page button opens the page and selects its first difference', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    await screen.findByRole('heading', { name: 'Page 4 of 12' })
    await user.click(screen.getByRole('button', { name: 'Page 2, matches' }))
    expect(screen.getByRole('heading', { name: 'Page 2 of 12' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { pressed: true, name: /jumps|extra|turns/ })).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Page 9, 1 difference' }))
    expect(screen.getByRole('button', { name: /APPROVED turns/ })).toHaveAttribute('aria-pressed', 'true')
  })

  it('a difference on many pages is one card, "Found on N pages"', async () => {
    const pages = Array.from({ length: 30 }, (_, i) => page(i + 1, { differences: 1 }))
    const repeated = finding('rep', pages.map((p) => p.page), { title: 'Hidden text on every page' })
    show(
      scan({ verdict: 'needs_review', page_count: 30, differences: 1, pages_affected: 30, findings: [repeated], pages, safe_text: pages.map((p) => safe(p.page)) }),
    )
    expect(await screen.findByRole('heading', { name: 'Found on 30 pages' })).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /Hidden text on every page/ })).toHaveLength(1)
    expect(screen.getByText('Pages 1–30')).toBeInTheDocument()
    expect(pageButtons()).toHaveLength(30)
    expect(screen.getByText('quarterly-report.pdf has 1 difference on all 30 of its pages.')).toBeInTheDocument()
  })
})

describe('report: slider', () => {
  it('announces the position and jumps to the ends', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    const slider = await screen.findByRole('slider', { name: 'Slide to look underneath' })
    expect(slider).toHaveValue('36')
    expect(slider).toHaveAttribute('aria-valuetext', '36% page, 64% file')
    await user.click(screen.getByRole('button', { name: 'Page only' }))
    expect(slider).toHaveAttribute('aria-valuetext', '100% page, 0% file')
    fireEvent.change(slider, { target: { value: '50' } })
    expect(slider).toHaveAttribute('aria-valuetext', '50% page, 50% file')
  })

  it('loads only the page that is shown', async () => {
    const user = userEvent.setup()
    const api = show(twelvePageScan())
    await screen.findByRole('img', { name: 'What the file says on page 4' })
    expect(api.calls.filter((c) => c.endsWith('/text'))).toEqual([`${SCAN}/pages/4/text`])
    expect(screen.getAllByRole('img', { name: /as it is drawn/ })).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Page 9, 1 difference' }))
    await screen.findByRole('img', { name: 'What the file says on page 9' })
    expect(api.calls.filter((c) => c.endsWith('/text'))).toEqual([`${SCAN}/pages/4/text`, `${SCAN}/pages/9/text`])
  })

  it('says when the page images were deleted, and keeps the rest', async () => {
    show(twelvePageScan({ files: 'expired', files_expire_at: null }))
    expect(await screen.findByText(/The page images were deleted after 24 hours/)).toBeInTheDocument()
    expect(screen.queryByRole('slider')).toBeNull()
    expect(screen.getByRole('region', { name: 'What’s different' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Send this text instead' })).toBeInTheDocument()
  })
})

describe('report: safe text', () => {
  it('shows marks as labelled tags and copies all pages with the marks kept', async () => {
    const user = userEvent.setup()
    const detail = twelvePageScan({
      safe_text: Array.from({ length: 12 }, (_, i) =>
        i === 3 ? safe(4, 'Total [uncertain: 100 | 900] and [hard to see: fine print]', { uncertain: 1, hard_to_see: 1 }) : safe(i + 1),
      ),
    })
    show(detail)
    const region = await screen.findByRole('region', { name: 'Send this text instead' })
    const uncertain = region.querySelector('[data-mark="uncertain"]')
    expect(uncertain).toHaveTextContent('uncertain: 100 or 900')
    expect(region.querySelector('[data-mark="hard_to_see"]')).toHaveTextContent('hard to see: fine print')
    expect(region).not.toHaveTextContent('[uncertain')

    await user.click(within(region).getByRole('button', { name: 'Copy all 12 pages' }))
    expect(within(region).getByRole('button', { name: 'Copied' })).toBeInTheDocument()
    const copied = await navigator.clipboard.readText()
    expect(copied).toContain('Page 4\nTotal [uncertain: 100 | 900] and [hard to see: fine print]')
    expect(copied.startsWith('Page 1\nText of page 1')).toBe(true)
    expect(copied).toContain('Page 12\nText of page 12')
  })

  it('says "Select the text to copy" when copying fails', async () => {
    const user = userEvent.setup()
    show(twelvePageScan())
    const region = await screen.findByRole('region', { name: 'Send this text instead' })
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    await user.click(within(region).getByRole('button', { name: 'Copy all 12 pages' }))
    expect(within(region).getByRole('button', { name: 'Select the text to copy' })).toBeInTheDocument()
  })

  it('labels text that was not cross-checked', async () => {
    show(
      scan({
        verdict: 'needs_review',
        pages: [page(1, { cross_check: 'ocr_only', note: 'Read by OCR only, not cross-checked.' })],
        safe_text: [safe(1, 'Scanned words', { cross_checked: false })],
      }),
    )
    const region = await screen.findByRole('region', { name: 'Send this text instead' })
    expect(within(region).getByText('Not cross-checked')).toBeInTheDocument()
  })
})

describe('report: states from design.md section 8', () => {
  it('passed: the page and the file match, and that is not truth', async () => {
    show(scan())
    expect(await screen.findByRole('heading', { level: 1, name: 'The page and the file match' })).toBeInTheDocument()
    expect(screen.getByText(/This doesn’t mean the content is true\./)).toBeInTheDocument()
    expect(screen.getByText('No differences between the page and the file.')).toBeInTheDocument()
  })

  it('one page: no page buttons and no filter', async () => {
    show(scan({ verdict: 'needs_review', differences: 1, pages_affected: 1, findings: [finding('a', [1])], pages: [page(1, { differences: 1 })] }))
    await screen.findByRole('heading', { level: 1, name: 'Don’t send this file to an AI yet' })
    expect(screen.queryByRole('navigation', { name: 'Pages' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Only pages with differences' })).toBeNull()
    expect(screen.getByText('quarterly-report.pdf has 1 difference.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copy the text' })).toBeInTheDocument()
  })

  it('blocked: the reason, and no report', async () => {
    show(scan({ verdict: 'blocked', pages: [], safe_text: [], rejected: { code: 'too_large', message: 'The file is larger than 10 MB.' } }))
    expect(await screen.findByRole('heading', { level: 1, name: 'We couldn’t check this file safely' })).toBeInTheDocument()
    expect(screen.getByText(/The file is larger than 10 MB\./)).toBeInTheDocument()
    expect(screen.queryByRole('slider')).toBeNull()
  })

  it('failed: never shown as passed, with Try again', async () => {
    show(scan({ status: 'failed', verdict: null, error: { code: 'interrupted', message: 'x' } }))
    expect(await screen.findByRole('heading', { level: 1, name: 'The check stopped before it finished' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(screen.queryByText(/match/i)).toBeNull()
  })

  it('failed: Try again without the file goes back to the upload screen', async () => {
    const user = userEvent.setup()
    show(scan({ status: 'failed', verdict: null }))
    await user.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(window.location.hash).toBe('#/')
  })

  it('still checking: the file name and progress, no verdict, then the report', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let polls = 0
    mockApi({
      [SCAN]: () => {
        polls += 1
        const body = polls === 1 ? scan({ status: 'checking', step: 'ocr', verdict: 'passed', pages_done: 2, pages_total: 12, page_count: 12 }) : scan()
        return new Response(JSON.stringify(body), { status: 200 })
      },
      ...textRoutes(1),
    })
    render(<ReportScreen id={SCAN_ID} />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Checking quarterly-report.pdf' })).toBeInTheDocument()
    expect(screen.getByText('Working, page 3 of 12')).toBeInTheDocument()
    expect(screen.queryByText(/match/i)).toBeNull()
    await act(() => vi.advanceTimersByTimeAsync(2100))
    expect(await screen.findByRole('heading', { level: 1, name: 'The page and the file match' })).toBeInTheDocument()
  })

  it('could not be cross-checked: neutral, never red, not counted as a difference', async () => {
    show(
      scan({
        verdict: 'needs_review',
        page_count: 3,
        pages: [page(1), page(2, { cross_check: 'ocr_only', note: 'Read by OCR only, not cross-checked.' }), page(3)],
        safe_text: [safe(1), safe(2, 'Scan', { cross_checked: false }), safe(3)],
      }),
    )
    expect(await screen.findByRole('heading', { level: 1, name: 'Some pages could only be read by eye' })).toBeInTheDocument()
    const button = screen.getByRole('button', { name: 'Page 2, not cross-checked' })
    expect(button).toHaveTextContent('2not cross-checked')
    expect(button.querySelector('.diff')).toBeNull()
    expect(screen.getByText('Page 2 could only be read by eye: there is no file text to compare with.')).toBeInTheDocument()
    expect(screen.queryByText(/\d+ differences?/)).toBeNull()
  })

  it('shows the fixed note on a page that was read by OCR only', async () => {
    const user = userEvent.setup()
    show(
      scan({
        verdict: 'needs_review',
        page_count: 2,
        pages: [page(1), page(2, { cross_check: 'ocr_only', note: 'Read by OCR only, not cross-checked.' })],
        safe_text: [safe(1), safe(2)],
      }),
    )
    await user.click(await screen.findByRole('button', { name: 'Page 2, not cross-checked' }))
    expect(screen.getByText('Read by OCR only, not cross-checked.')).toBeInTheDocument()
  })

  it('unsure blank: the same neutral style with its own note', async () => {
    show(
      scan({
        verdict: 'needs_review',
        pages: [page(1, { cross_check: 'unsure_blank', note: 'Could not confirm the page is blank.' })],
        safe_text: [safe(1, '')],
      }),
    )
    expect(await screen.findByRole('heading', { level: 1, name: 'Some pages could only be read by eye' })).toBeInTheDocument()
    expect(screen.getByText('Could not confirm the page is blank.')).toBeInTheDocument()
  })

  it('a check that does not exist says so', async () => {
    mockApi({ [SCAN]: () => apiError(404, 'scan_not_found') })
    render(<ReportScreen id={SCAN_ID} />)
    expect(await screen.findByRole('heading', { level: 1, name: 'We couldn’t find this check' })).toBeInTheDocument()
  })

  it('a lost connection offers Try again', async () => {
    let calls = 0
    mockApi({
      [SCAN]: () => {
        calls += 1
        return calls === 1 ? apiError(503, 'database_unavailable') : new Response(JSON.stringify(scan()), { status: 200 })
      },
      ...textRoutes(1),
    })
    const user = userEvent.setup()
    render(<ReportScreen id={SCAN_ID} />)
    expect(await screen.findByRole('heading', { level: 1, name: 'We couldn’t load this report' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'The page and the file match' })).toBeInTheDocument()
  })
})

describe('report: text from the PDF is plain text', () => {
  it('never renders document text as HTML', async () => {
    const evil = '<img src=x onerror=alert(1)><script>alert(2)</script>'
    const detail = scan({
      file_name: evil + '.pdf',
      verdict: 'needs_review',
      differences: 1,
      pages_affected: 1,
      findings: [finding('a', [1], { title: evil, explanation: evil })],
      pages: [page(1, { differences: 1 })],
      safe_text: [safe(1, evil)],
    })
    mockApi({ [SCAN]: detail, [`${SCAN}/pages/1/text`]: pageText(1, [extraction([[evil, 10, 10, 100, 20]])]) })
    const { container } = render(<ReportScreen id={SCAN_ID} />)
    await screen.findByRole('img', { name: 'What the file says on page 1' })
    expect(container.querySelector('script')).toBeNull()
    expect(container.querySelectorAll('img')).toHaveLength(1) // only the page image
    expect(container.querySelector('img')?.getAttribute('src')).toBe(`/api/scans/${SCAN_ID}/pages/1`)
    expect(screen.getAllByText(new RegExp(evil.replace(/[()]/g, '\\$&'))).length).toBeGreaterThan(0)
  })
})
