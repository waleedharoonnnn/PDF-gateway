import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'
import { clearPageTextCache } from '../api/hooks'
import { forgetSources } from '../lib/submissions'

// jsdom has no layout: scrolling is a no-op.
window.scrollTo = () => {}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.useRealTimers()
  clearPageTextCache()
  forgetSources()
  window.location.hash = ''
})
