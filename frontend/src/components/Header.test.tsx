import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AccountContext } from './account'
import { Header } from './Header'

describe('header', () => {
  it('links the app name to the upload screen once someone is in (guest or user)', () => {
    for (const me of [
      { kind: 'guest', email: null, via: 'cookie' },
      { kind: 'user', email: 'a@example.com', via: 'cookie' },
    ] as const) {
      const { unmount } = render(
        <AccountContext.Provider value={{ me, logOut: () => {} }}>
          <Header>{null}</Header>
        </AccountContext.Provider>,
      )
      expect(screen.getByRole('link', { name: 'PDF Gateway' })).toHaveAttribute('href', '#/')
      unmount()
    }
  })

  it('keeps the name plain text before anyone is in (login screen)', () => {
    render(<Header>{null}</Header>)
    expect(screen.getByText('PDF Gateway')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'PDF Gateway' })).not.toBeInTheDocument()
  })
})
