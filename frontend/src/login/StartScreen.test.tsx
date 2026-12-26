import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import App from '../App'
import { csrfToken } from '../api/client'
import { GUEST, LIMITS, json, mockApi } from '../test/fixtures'

const USER = { kind: 'user', email: 'ana@example.com', via: 'cookie' }
const SIGNED_OUT = () => json({ error: { code: 'not_signed_in', message: 'Sign in first.' } }, 401)
const UPLOAD = { 'GET /limits': LIMITS, 'GET /scans': { scans: [] } }
const GOOD = 'harbor lights 42'

async function openSignIn(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: 'Continue with email' }))
  return screen.getByRole('dialog', { name: 'Sign in' })
}

describe('Start screen (design/pdf-gateway-landing.html)', () => {
  it('is shown when nobody is signed in: the question, Continue with email, and Continue as guest', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    const { container } = render(<App />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Do you trust your PDFs?' })).toBeInTheDocument()
    expect(screen.getByText('PDF Gateway', { selector: 'header div' })).toBeInTheDocument()
    expect(screen.getByText('There may be something in them you never see. Your AI reads it anyway.')).toBeInTheDocument()
    const buttons = screen.getAllByRole('button').map((b) => b.textContent)
    expect(buttons).toEqual(['Continue with email', 'Continue as guest'])
    expect(container.querySelector('[role="dialog"]')).toBeNull()
  })

  it('shows the four tricks, the test line, the three verdicts and the footer', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    render(<App />)
    await screen.findByRole('heading', { level: 1 })
    for (const word of ['APPROVED', 'DECLINED', 'UNTIED', 'UNITED', 'REJECT', 'changed to ACCEPT']) {
      expect(screen.getByText(word)).toBeInTheDocument()
    }
    expect(screen.getByText('The font draws one letter and stores another.')).toBeInTheDocument()
    expect(screen.getByText('Extra words are there, but invisible.')).toBeInTheDocument()
    expect(
      screen.getByText('In our own test, ChatGPT and Claude were fooled by all four of these. Grok was fooled by one.'),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 2, name: 'Check it before your AI reads it' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
      'Passed',
      'Needs review',
      'Blocked',
    ])
    expect(screen.getByText('Files are deleted after 24 hours, reports after 30 days.')).toBeInTheDocument()
  })

  it('lifts the page corner with the slider', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    render(<App />)
    const slider = await screen.findByRole('slider', { name: 'Lift the page' })
    expect(slider).toHaveValue('78')
    expect(slider).toHaveAttribute('max', '92')
    const sheet = screen.getByText('Invoice').closest('[style]') as HTMLElement
    expect(sheet.style.getPropertyValue('--lift')).toBe('78')
    const { fireEvent } = await import('@testing-library/react')
    fireEvent.change(slider, { target: { value: '20' } })
    expect(sheet.style.getPropertyValue('--lift')).toBe('20')
    // The folded-over corner is decoration.
    expect(sheet.querySelector('[aria-hidden="true"]')).not.toBeNull()
  })

  it('How it works scrolls to its section and leaves the URL alone', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    const user = userEvent.setup()
    render(<App />)
    const link = await screen.findByRole('link', { name: 'How it works' })
    const before = window.location.hash
    await user.click(link)
    expect(window.location.hash).toBe(before)
    expect(document.getElementById('how')).toHaveFocus()
  })

  it('a guest goes straight to checking', async () => {
    let signedIn = false
    const { calls } = mockApi({
      ...UPLOAD,
      'GET /auth/me': () => (signedIn ? json(GUEST) : SIGNED_OUT()),
      'POST /auth/guest': () => {
        signedIn = true
        return json(GUEST)
      },
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Continue as guest' }))
    expect(await screen.findByText('Drop a PDF here')).toBeInTheDocument()
    expect(screen.getByText('Guest')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Sign up' })).toHaveAttribute('href', '#/signup')
    expect(calls).toContain('POST /auth/guest')
  })

  it('never shows the app when the API cannot be reached', async () => {
    mockApi({ 'GET /auth/me': () => json({ error: { code: 'unavailable', message: 'x' } }, 503) })
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'We couldn’t reach the checker' })).toBeInTheDocument()
    expect(screen.queryByText('Drop a PDF here')).not.toBeInTheDocument()
  })

  it('returns to the start screen when the session ends', async () => {
    let signedIn = true
    mockApi({
      'GET /limits': LIMITS,
      'GET /auth/me': () => (signedIn ? json(USER) : SIGNED_OUT()),
      'GET /scans': () => (signedIn ? json({ scans: [] }) : SIGNED_OUT()),
      'POST /auth/logout': () => {
        signedIn = false
        return new Response(null, { status: 204 })
      },
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Log out' }))
    expect(await screen.findByRole('button', { name: 'Continue as guest' })).toBeInTheDocument()
  })
})

describe('Sign-in pop-up', () => {
  it('opens with focus on the email, and closes with ×, Esc or a click outside', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    const user = userEvent.setup()
    render(<App />)
    let dialog = await openSignIn(user)
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(within(dialog).getByLabelText('Email')).toHaveFocus()
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Continue with email' })).toHaveFocus()

    dialog = await openSignIn(user)
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await openSignIn(user)
    await user.click(screen.getByRole('button', { name: 'Close sign in' }))
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('keeps the keyboard inside while open', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    const user = userEvent.setup()
    render(<App />)
    const dialog = await openSignIn(user)
    for (let i = 0; i < 12; i++) {
      await user.tab()
      expect(dialog.contains(document.activeElement)).toBe(true)
    }
  })

  it('shows and hides the password', async () => {
    mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT })
    const user = userEvent.setup()
    render(<App />)
    const dialog = await openSignIn(user)
    const pass = within(dialog).getByLabelText('Password')
    expect(pass).toHaveAttribute('type', 'password')
    await user.click(within(dialog).getByRole('button', { name: 'Show' }))
    expect(pass).toHaveAttribute('type', 'text')
    await user.click(within(dialog).getByRole('button', { name: 'Hide' }))
    expect(pass).toHaveAttribute('type', 'password')
  })

  it('signs in, says what is missing first, and shows the API’s wording when wrong', async () => {
    let attempts = 0
    mockApi({
      ...UPLOAD,
      'GET /auth/me': SIGNED_OUT,
      'POST /auth/login': (_url, init) => {
        attempts += 1
        const body = JSON.parse(String(init?.body)) as { email: string; password: string }
        if (body.password !== 'right password') {
          return json({ error: { code: 'wrong_login', message: 'The email or password is not right.' } }, 401)
        }
        return json(USER)
      },
    })
    const user = userEvent.setup()
    render(<App />)
    const dialog = await openSignIn(user)
    const submit = within(dialog).getByRole('button', { name: 'Sign in' })
    await user.click(submit)
    expect(within(dialog).getByText('Enter your email address.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Email'), 'ana@example.com')
    await user.click(submit)
    expect(within(dialog).getByText('Enter your password.')).toBeInTheDocument()
    expect(attempts).toBe(0)
    await user.type(within(dialog).getByLabelText('Password'), 'wrong one')
    await user.click(submit)
    expect(await within(dialog).findByText('The email or password is not right.')).toBeInTheDocument()
    await user.clear(within(dialog).getByLabelText('Password'))
    await user.type(within(dialog).getByLabelText('Password'), 'right password')
    await user.click(submit)
    expect(await screen.findByText('ana@example.com')).toBeInTheDocument()
    expect(attempts).toBe(2)
  })

  it('signs up with a confirmed password, ticking each rule as it is met', async () => {
    const { calls } = mockApi({ ...UPLOAD, 'GET /auth/me': SIGNED_OUT, 'POST /auth/signup': USER })
    const user = userEvent.setup()
    render(<App />)
    let dialog = await openSignIn(user)
    await user.click(within(dialog).getByRole('button', { name: 'Sign up' }))
    dialog = screen.getByRole('dialog', { name: 'Sign up' })
    expect(within(dialog).queryByText(/No email is sent/)).not.toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Email'), 'ana@example.com')
    const rules = within(dialog).getByRole('list', { name: 'Password rules' })
    expect(within(rules).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      '○At least 8 characters, not yet',
      '○A letter, not yet',
      '○A number, not yet',
      '○Not the same as your email, not yet',
    ])
    await user.type(within(dialog).getByLabelText('Password'), 'harbor lights')
    expect(within(rules).getByText('At least 8 characters').textContent).toContain('✓')
    expect(within(rules).getByText(/A number/).textContent).toContain('not yet')

    const submit = within(dialog).getByRole('button', { name: 'Sign up' })
    await user.click(submit)
    expect(within(dialog).getByText('The password does not meet every rule yet.')).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('Password'), ' 42')
    expect(within(rules).getAllByText(/done/)).toHaveLength(4)

    await user.type(within(dialog).getByLabelText('Confirm password'), 'harbor lights 4')
    expect(within(dialog).getByText('Passwords do not match yet')).toBeInTheDocument()
    await user.click(submit)
    expect(within(dialog).getByText('The two passwords do not match.')).toBeInTheDocument()
    expect(calls).not.toContain('POST /auth/signup')

    await user.type(within(dialog).getByLabelText('Confirm password'), '2')
    expect(within(dialog).getByText('Passwords match')).toBeInTheDocument()
    await user.click(submit)
    expect(await screen.findByText('ana@example.com')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })

  it('a guest’s Sign up opens the pop-up over the upload screen, and closing it goes back', async () => {
    window.location.hash = '#/signup'
    mockApi({ ...UPLOAD })
    const user = userEvent.setup()
    render(<App />)
    const dialog = await screen.findByRole('dialog', { name: 'Sign up' })
    expect(screen.getByText('Drop a PDF here').closest('[inert]')).not.toBeNull()
    await user.click(within(dialog).getByRole('button', { name: 'Close' }))
    expect(window.location.hash).toBe('#/')
    expect(await screen.findByText('Drop a PDF here')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })

  it('a guest who signs up keeps checking as a user', async () => {
    window.location.hash = '#/signup'
    let user_ = false
    mockApi({
      ...UPLOAD,
      'GET /auth/me': () => json(user_ ? USER : GUEST),
      'POST /auth/signup': () => {
        user_ = true
        return json(USER)
      },
    })
    const user = userEvent.setup()
    render(<App />)
    const dialog = await screen.findByRole('dialog', { name: 'Sign up' })
    await user.type(within(dialog).getByLabelText('Email'), 'ana@example.com')
    await user.type(within(dialog).getByLabelText('Password'), GOOD)
    await user.type(within(dialog).getByLabelText('Confirm password'), GOOD)
    await user.click(within(dialog).getByRole('button', { name: 'Sign up' }))
    expect(await screen.findByText('ana@example.com')).toBeInTheDocument()
    expect(window.location.hash).toBe('#/')
  })
})

describe('CSRF token', () => {
  it('is read from its cookie and sent on requests that change something', async () => {
    document.cookie = 'gw_csrf=abc123; path=/'
    expect(csrfToken()).toBe('abc123')
    const seen: (string | null)[] = []
    mockApi({
      ...UPLOAD,
      'POST /auth/logout': (_url, init) => {
        seen.push(new Headers(init?.headers).get('X-CSRF-Token'))
        return new Response(null, { status: 204 })
      },
      'GET /auth/me': (_url, init) => {
        seen.push(new Headers(init?.headers).get('X-CSRF-Token'))
        return json(USER)
      },
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Log out' }))
    expect(seen[0]).toBeNull() // GET: none
    expect(seen.at(-1)).toBe('abc123')
    document.cookie = 'gw_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
  })
})
