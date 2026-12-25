import type { PageSummary } from '../api/schema'
import { plural } from './format'

// What a page button shows. Only "diff" is red. The neutral kinds are never red and never
// "OK": a page that could not be fully checked must not look like a match (design.md 8).
export type PageKind = 'diff' | 'unchecked' | 'unsure_blank' | 'unclear' | 'incomplete' | 'ok'

export function isUnchecked(page: PageSummary): boolean {
  return page.cross_check === 'ocr_only' || page.cross_check === 'partly'
}

export function isIncomplete(page: PageSummary): boolean {
  return (
    page.check_errors.length > 0 ||
    page.extractor_errors.length > 0 ||
    page.compare_limit ||
    page.actualtext_unchecked > 0
  )
}

/** The page and the file agree and every check ran: the only state that shows "OK". */
export function isMatch(page: PageSummary): boolean {
  return (
    page.differences === 0 &&
    (page.cross_check === 'checked' || page.cross_check === 'blank') &&
    !page.low_confidence &&
    !isIncomplete(page)
  )
}

export function pageKind(page: PageSummary): PageKind {
  if (page.differences > 0) return 'diff'
  if (isUnchecked(page)) return 'unchecked'
  if (page.cross_check === 'unsure_blank') return 'unsure_blank'
  if (page.low_confidence) return 'unclear'
  if (isIncomplete(page)) return 'incomplete'
  return 'ok'
}

/** The short tag inside a 64 × 80 page button. */
export function pageTag(page: PageSummary): string {
  switch (pageKind(page)) {
    case 'diff':
      return String(page.differences)
    case 'unchecked':
      return 'not cross-checked'
    case 'unsure_blank':
      return 'not cross-checked'
    case 'unclear':
      return 'unclear'
    case 'incomplete':
      return 'incomplete'
    case 'ok':
      return 'OK'
  }
}

/** The full sentence for screen readers: "Page 4, 2 differences". */
export function pageLabel(page: PageSummary): string {
  const parts = [`Page ${page.page}`]
  if (page.differences > 0) parts.push(plural(page.differences, 'difference'))
  if (isUnchecked(page)) parts.push('not cross-checked')
  if (page.cross_check === 'unsure_blank') parts.push('could not confirm the page is blank')
  if (page.low_confidence) parts.push('could not be read clearly')
  if (isIncomplete(page)) parts.push('some checks did not finish')
  if (parts.length === 1) parts.push('matches')
  return parts.join(', ')
}
