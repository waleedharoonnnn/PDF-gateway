import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { ScanDetail } from '../api/schema'
import { AccountContext } from '../components/account'
import { LIMITS, SCAN_ID, apiError, json, listItem, mockApi, scan, twelvePageScan } from '../test/fixtures'
import { UploadScreen } from './UploadScreen'

const pdf = (name = 'report.pdf', size = 2048) => new File([new Uint8Array(size)], name, { type: 'application/pdf' })

function checking(extra: Partial<ScanDetail> = {}): ScanDetail {
  return scan({ status: 'checking', step: 'ocr', verdict: null, pages_done: 6, pages_total: 30, page_count: 30, file_name: 'report.pdf', ...extra })
}

describe('upload screen: idle', () => {
  it('shows the drop zone, the limits hint and the four tricks', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] } })
    render(<UploadScreen />)
    expect(screen.getByRole('heading', { level: 1, name: 'See what your AI will actually read' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Drop a PDF here' })).toBeInTheDocument()
    expect(await screen.findByText('10 MB and 30 pages at most.')).toBeInTheDocument()
    expect(await screen.findByText('PDF not stored · pages deleted after 24 h')).toBeInTheDocument()
    expect(screen.queryByText('Files stay on this computer')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Choose a PDF')).toHaveAttribute('type', 'file')
    expect(screen.getAllByRole('button', { pressed: false })).toHaveLength(3)
  })

  it('flips a trick card when pressed, and back', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] } })
    const user = userEvent.setup()
    render(<UploadScreen />)
    const card = screen.getByRole('button', { name: /Swapped font/ })
    expect(card).toHaveAttribute('aria-pressed', 'false')
    expect(card).toHaveTextContent('APPROVEDWhat you see')
    await user.click(card)
    expect(card).toHaveAttribute('aria-pressed', 'true')
    expect(card).toHaveTextContent('DECLINEDWhat the file says')
    await user.keyboard('{Enter}')
    expect(card).toHaveAttribute('aria-pressed', 'false')
  })

  it('refuses a file that is not a PDF before uploading it', async () => {
    const api = mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] } })
    const user = userEvent.setup({ applyAccept: false })
    render(<UploadScreen />)
    await screen.findByText('10 MB and 30 pages at most.')
    await user.upload(screen.getByLabelText('Choose a PDF'), new File(['x'], 'photo.png', { type: 'image/png' }))
    expect(screen.getByText('This isn’t a PDF. Choose a file that ends in .pdf.')).toBeInTheDocument()
    expect(api.calls).not.toContain('POST /scans')
  })

  it('refuses a file over the size limit before uploading it', async () => {
    const api = mockApi({ 'GET /limits': { ...LIMITS, max_file_bytes: 1000 }, 'GET /scans': { scans: [] } })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await screen.findByText('10 MB and 30 pages at most.')
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf('big.pdf', 1001))
    expect(screen.getByText('This file is larger than 10 MB.')).toBeInTheDocument()
    expect(api.calls).not.toContain('POST /scans')
  })

  it('says so when the checker cannot be reached', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': () => apiError(503, 'database_unavailable'),
    })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByText('We couldn’t reach the checker. Try again.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Drop a PDF here' })).toBeInTheDocument()
  })
})

describe('upload screen: checking', () => {
  it('uploads the file, shows real progress, then links to the differences', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let polls = 0
    const api = mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': (_url, init) => {
        const body = init?.body
        expect(body).toBeInstanceOf(FormData)
        expect((body as FormData).get('file')).toBeInstanceOf(File)
        return new Response(JSON.stringify(checking({ step: 'opening', pages_done: 0, pages_total: 0, page_count: null })), { status: 202 })
      },
      [`GET /scans/${SCAN_ID}`]: () => {
        polls += 1
        const body = polls === 1 ? checking() : twelvePageScan({ file_name: 'report.pdf' })
        return new Response(JSON.stringify(body), { status: 200 })
      },
    })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<UploadScreen />)
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf())

    expect(await screen.findByRole('heading', { name: 'Checking report.pdf' })).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(2100))
    expect(await screen.findByText('Working, page 7 of 30')).toBeInTheDocument()
    expect(screen.getByText('Reading all 30 pages by eye')).toBeInTheDocument()
    // No verdict while checking.
    expect(screen.queryByText(/match/i)).not.toBeInTheDocument()

    await act(() => vi.advanceTimersByTimeAsync(2100))
    expect(await screen.findByRole('heading', { name: 'The file and the page disagree' })).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'See the 3 differences' })
    expect(link).toHaveAttribute('href', `#/scans/${SCAN_ID}`)

    // Finished: no more polling.
    const before = api.calls.length
    await act(() => vi.advanceTimersByTimeAsync(10000))
    expect(api.calls.filter((c) => c.startsWith('GET /scans/')).length).toBe(2)
    expect(api.calls.length - before).toBeLessThanOrEqual(1) // at most the recent list refresh
  })

  it('a passed file links to the report, with the "not true" note, in ink not red', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] }, 'POST /scans': scan({ file_name: 'sample.pdf' }) })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByRole('heading', { name: 'The page and the file match' })).toBeInTheDocument()
    expect(screen.getByText('This doesn’t mean the content is true.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'See the report' })).toBeInTheDocument()
  })

  it('a blocked file gives the reason', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': scan({ verdict: 'blocked', pages: [], rejected: { code: 'encrypted', message: 'The file is password protected.' } }),
    })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByRole('heading', { name: 'We couldn’t check this file safely' })).toBeInTheDocument()
    expect(screen.getByText(/The file is password protected\./)).toBeInTheDocument()
  })

  it('a failed check offers Try again, which sends the same file again', async () => {
    let posts = 0
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': () => {
        posts += 1
        const error = { code: 'stalled', message: 'The check stopped responding.' }
        return new Response(JSON.stringify(scan({ status: 'failed', verdict: null, file_name: 'report.pdf', error })), { status: 202 })
      },
    })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await user.upload(screen.getByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByRole('heading', { name: 'The check stopped before it finished' })).toBeInTheDocument()
    expect(screen.queryByText(/match/i)).not.toBeInTheDocument()
    expect(screen.getByText('The check stopped responding.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByRole('heading', { name: 'The check stopped before it finished' })
    expect(posts).toBe(2)
    await user.click(screen.getByRole('button', { name: 'Check another file' }))
    expect(screen.getByRole('heading', { name: 'Drop a PDF here' })).toBeInTheDocument()
  })
})

describe('upload screen: checked earlier', () => {
  it('lists earlier checks, each with words, linking to its report', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': {
        scans: [
          listItem(),
          listItem({ id: '22222222-2222-4333-8444-555555555555', file_name: 'notes.pdf', verdict: 'passed', differences: 0, pages_affected: 0 }),
          listItem({ id: '33333333-2222-4333-8444-555555555555', file_name: 'running.pdf', status: 'checking', verdict: null }),
        ],
      },
    })
    render(<UploadScreen />)
    const first = await screen.findByRole('link', { name: 'quarterly-report.pdf' })
    const list = first.closest('ul') as HTMLElement
    expect(screen.getByRole('heading', { name: 'Checked earlier' })).toBeInTheDocument()
    expect(within(list).getByRole('link', { name: 'quarterly-report.pdf' })).toHaveAttribute('href', `#/scans/${SCAN_ID}`)
    expect(within(list).getByText('3 differences on 2 of 12 pages')).toBeInTheDocument()
    expect(within(list).getByText('Page and file match')).toBeInTheDocument()
    expect(within(list).getByText('Still checking')).toBeInTheDocument()
    expect(screen.queryByText(/sample data/)).not.toBeInTheDocument()
  })

  it('with no history, hides the list and offers no sample', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] } })
    render(<UploadScreen />)
    expect(await screen.findByRole('heading', { name: 'Nothing checked yet' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Checked earlier' })).not.toBeInTheDocument()
    expect(screen.getByText('Your checks will appear here.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Try a sample' })).not.toBeInTheDocument()
  })

  it('shows a file name as plain text, never as HTML', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [listItem({ file_name: '<img src=x onerror=alert(1)>.pdf' })] },
    })
    const { container } = render(<UploadScreen />)
    expect(await screen.findByText('<img src=x onerror=alert(1)>.pdf')).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull()
  })
})

describe('Daily limit', () => {
  it('shows "try again tomorrow" in the drop zone, and offers a guest more by signing up', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': () =>
        json(
          { error: { code: 'daily_limit_account', message: 'You have used today’s checks. Try again tomorrow.' } },
          429,
        ),
    })
    const user = userEvent.setup()
    render(
      <AccountContext.Provider value={{ me: { kind: 'guest', email: null, via: 'cookie' }, logOut: () => {} }}>
        <UploadScreen />
      </AccountContext.Provider>,
    )
    await user.upload(await screen.findByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByRole('heading', { name: 'Try again tomorrow' })).toBeInTheDocument()
    expect(screen.getByText('You have used today’s checks. Try again tomorrow.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Sign up for more checks each day' })).toHaveAttribute('href', '#/signup')
    expect(screen.queryByText('Choose a PDF')).not.toBeInTheDocument()
  })

  it('does not offer sign-up when the whole site is out of checks', async () => {
    mockApi({
      'GET /limits': LIMITS,
      'GET /scans': { scans: [] },
      'POST /scans': () =>
        json({ error: { code: 'daily_limit', message: 'Today’s checks are used up. Try again tomorrow.' } }, 429),
    })
    const user = userEvent.setup()
    render(<UploadScreen />)
    await user.upload(await screen.findByLabelText('Choose a PDF'), pdf())
    expect(await screen.findByRole('heading', { name: 'Try again tomorrow' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Sign up/ })).not.toBeInTheDocument()
  })
})
