import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import App from '../App'
import { csrfToken } from '../api/client'
import { GUEST, LIMITS, json, mockApi } from '../test/fixtures'

const USER = { kind: 'user', email: 'ana@example.com', via: 'cookie' }
const SIGNED_OUT = () => json({ error: { code: 'not_signed_in', message: 'Sign in first.' } }, 401)
const UPLOAD = { 'GET /limits': LIMITS, 'GET /scans': { scans: [] } }

describe('Login screen', () => {
  it('is shown when nobody is signed in, and a guest goes straight to checking', async () => {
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
    expect(await screen.findByRole('heading', { name: 'Log in with your email' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Continue as guest' }))
    expect(await screen.findByText('Drop a PDF here')).toBeInTheDocument()
    expect(screen.getByText('Guest')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Sign up' })).toHaveAttribute('href', '#/signup')
    expect(calls).toContain('POST /auth/guest')
  })

  it('logs in with email and password, and shows the API’s wording when wrong', async () => {
    let attempts = 0
    mockApi({
      ...UPLOAD,
      'GET /auth/me': SIGNED_OUT,
      'POST /auth/login': async (_url, init) => {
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
    await user.type(await screen.findByLabelText('Email'), 'ana@example.com')
    await user.type(screen.getByLabelText('Password'), 'wrong one')
    const submit = screen.getAllByRole('button', { name: 'Log in' }).at(-1)!
    await user.click(submit)
    expect(await screen.findByText('The email or password is not right.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('Password'))
    await user.type(screen.getByLabelText('Password'), 'right password')
    await user.click(submit)
    expect(await screen.findByText('ana@example.com')).toBeInTheDocument()
    expect(attempts).toBe(2)
  })

  it('signs up, checking the password length first', async () => {
    const { calls } = mockApi({
      ...UPLOAD,
      'GET /auth/me': SIGNED_OUT,
      'POST /auth/signup': USER,
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Sign up' }))
    expect(screen.getByRole('heading', { name: 'Make an account' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Email'), 'ana@example.com')
    await user.type(screen.getByLabelText('Password'), 'short')
    const submit = screen.getAllByRole('button', { name: 'Sign up' }).at(-1)!
    await user.click(submit)
    expect(screen.getByText('Use a password of at least 8 characters.')).toBeInTheDocument()
    expect(calls).not.toContain('POST /auth/signup')
    await user.type(screen.getByLabelText('Password'), ' and longer')
    await user.click(submit)
    expect(await screen.findByText('ana@example.com')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Log out' })).toBeInTheDocument()
  })

  it('returns to the login screen when the session ends', async () => {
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

  it('never shows the app when the API cannot be reached', async () => {
    mockApi({ 'GET /auth/me': () => json({ error: { code: 'unavailable', message: 'x' } }, 503) })
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'We couldn’t reach the checker' })).toBeInTheDocument()
    expect(screen.queryByText('Drop a PDF here')).not.toBeInTheDocument()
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
