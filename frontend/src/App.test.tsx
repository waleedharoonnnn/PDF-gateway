import { act, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import App from './App'
import { LIMITS, SCAN_ID, mockApi, scan } from './test/fixtures'

describe('App', () => {
  it('shows the upload screen by default and a report for #/scans/<id>', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] }, [`GET /scans/${SCAN_ID}`]: scan() })
    render(<App />)
    expect(await screen.findByRole('heading', { level: 1, name: 'See what your AI will actually read' })).toBeInTheDocument()

    await act(async () => {
      window.location.hash = `#/scans/${SCAN_ID}`
      window.dispatchEvent(new HashChangeEvent('hashchange'))
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'The page and the file match' })).toBeInTheDocument()
    expect(document.title).toBe('Report · PDF Gateway')
  })

  it('treats an unknown hash as the upload screen', async () => {
    mockApi({ 'GET /limits': LIMITS, 'GET /scans': { scans: [] } })
    window.location.hash = '#/scans/not-an-id'
    render(<App />)
    expect(await screen.findByRole('heading', { level: 1, name: 'See what your AI will actually read' })).toBeInTheDocument()
    expect(screen.getByText('Choose a PDF')).toBeInTheDocument()
  })
})
