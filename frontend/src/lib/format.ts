// Small wording helpers. Sentence case, no exclamation marks (design.md section 9).

export function plural(n: number, one: string, many = one + 's'): string {
  return `${n} ${n === 1 ? one : many}`
}

/** "page 3", "pages 3 and 7", "pages 1, 2 and 5". Long runs become ranges: "pages 1–30". */
export function listPages(pages: readonly number[]): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b)
  if (sorted.length === 0) return 'no pages'
  if (sorted.length === 1) return `page ${sorted[0]}`
  const parts: string[] = []
  let start = sorted[0]
  let prev = sorted[0]
  const flush = () => {
    if (prev - start >= 2) parts.push(`${start}–${prev}`)
    else if (prev === start) parts.push(String(start))
    else parts.push(String(start), String(prev))
  }
  for (const n of sorted.slice(1)) {
    if (n === prev + 1) {
      prev = n
      continue
    }
    flush()
    start = n
    prev = n
  }
  flush()
  const last = parts.pop()
  return parts.length ? `pages ${parts.join(', ')} and ${last}` : `pages ${last}`
}

export function capitalize(text: string): string {
  return text ? text[0].toUpperCase() + text.slice(1) : text
}

/** "10 MB" or "4.5 MB". */
export function megabytes(mb: number): string {
  return `${Number.isInteger(mb) ? mb : mb.toFixed(1).replace(/\.0$/, '')} MB`
}

/** "3 differences on 2 of 12 pages", or "2 differences" for a one-page file. */
export function differencesOnPages(differences: number, affected: number, total: number): string {
  const diffs = plural(differences, 'difference')
  if (total <= 1) return diffs
  return `${diffs} on ${affected} of ${total} pages`
}

/**
 * The note in the header (design.md section 6): what happens to the file, the same on the
 * laptop and the hosted site. The PDF is only held in memory during the check.
 */
export function filesNote(retentionHours: number | null): string {
  if (retentionHours === null) return 'PDF not stored'
  const hours = Number.isInteger(retentionHours) ? String(retentionHours) : retentionHours.toFixed(1)
  return `PDF not stored · pages deleted after ${hours} h`
}
