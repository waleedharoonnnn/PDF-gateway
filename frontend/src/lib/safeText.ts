import type { SafeTextPage } from '../api/schema'

// The scanner marks words it could not read with certainty (docs/verdicts.md):
//   [uncertain: A | B]   the two readings of the page differ; "(nothing)" = no words
//   [hard to see: W]     faint or tiny words a person may miss
// They are shown as labelled tags and kept as they are in the copied text.

export type Segment =
  | { kind: 'text'; text: string }
  | { kind: 'uncertain'; first: string; second: string; raw: string }
  | { kind: 'hard_to_see'; text: string; raw: string }

const MARK = /\[uncertain: ([^\]|]*) \| ([^\]]*)\]|\[hard to see: ([^\]]*)\]/g

export function parseSafeText(text: string): Segment[] {
  const segments: Segment[] = []
  let last = 0
  for (const match of text.matchAll(MARK)) {
    const start = match.index
    if (start > last) segments.push({ kind: 'text', text: text.slice(last, start) })
    if (match[3] !== undefined) {
      segments.push({ kind: 'hard_to_see', text: match[3], raw: match[0] })
    } else {
      segments.push({ kind: 'uncertain', first: match[1], second: match[2], raw: match[0] })
    }
    last = start + match[0].length
  }
  if (last < text.length) segments.push({ kind: 'text', text: text.slice(last) })
  return segments
}

/** All pages, as they are copied: "Page N" before each page's text, marks kept. */
export function copyText(pages: readonly SafeTextPage[]): string {
  return pages
    .map((p) => {
      const label = p.cross_checked ? '' : 'Not cross-checked\n'
      return `Page ${p.page}\n${label}${p.text}`.trimEnd()
    })
    .join('\n\n')
}
