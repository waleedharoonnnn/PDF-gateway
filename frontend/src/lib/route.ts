import { useSyncExternalStore } from 'react'

// Two screens, in the URL hash so a reload or a shared link reopens a report:
//   #/              upload
//   #/scans/<id>    report
export type Route = { name: 'upload' } | { name: 'report'; id: string }

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function parseRoute(hash: string): Route {
  const match = /^#\/scans\/([^/?#]+)\/?$/.exec(hash)
  if (match && UUID.test(match[1])) return { name: 'report', id: match[1].toLowerCase() }
  return { name: 'upload' }
}

export function reportHref(id: string): string {
  return '#/scans/' + id
}

export const UPLOAD_HREF = '#/'

export function navigate(href: string): void {
  if (window.location.hash === href) return
  window.location.hash = href
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener('hashchange', onChange)
  return () => window.removeEventListener('hashchange', onChange)
}

export function useHash(): string {
  return useSyncExternalStore(subscribe, () => window.location.hash)
}
