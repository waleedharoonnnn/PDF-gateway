import type { PageSummary, ScanDetail } from '../api/schema'
import { capitalize, listPages, plural } from './format'
import { isIncomplete, isMatch, isUnchecked } from './pages'

// Headlines from design.md section 8 and the design HTML. Answer first: the headline
// says what to do, the summary says why. The file name is shown as plain text.

export interface Headline {
  title: string
  summary: string
}

export const TITLES = {
  differences: 'Don’t send this file to an AI yet',
  passed: 'The page and the file match',
  unclear: 'We couldn’t read some pages clearly',
  unchecked: 'Some pages could only be read by eye',
  blocked: 'We couldn’t check this file safely',
  failed: 'The check stopped before it finished',
} as const

export const NOT_TRUE_NOTE = 'This doesn’t mean the content is true.'

function pagesWhere(pages: readonly PageSummary[], test: (p: PageSummary) => boolean): number[] {
  return pages.filter(test).map((p) => p.page)
}

export function checkingTitle(fileName: string): string {
  return `Checking ${fileName}`
}

/** "on 2 of its 12 pages", "on all 12 of its pages", "on both of its pages", "" (one page). */
function onPages(affected: number, total: number): string {
  if (total <= 1) return ''
  if (affected >= total) return total === 2 ? ' on both of its pages' : ` on all ${total} of its pages`
  return ` on ${affected} of its ${total} pages`
}

export function reportHeadline(scan: ScanDetail): Headline {
  const name = scan.file_name
  if (scan.status === 'failed') {
    return {
      title: TITLES.failed,
      summary: `${name} was not checked to the end, so it has no result.`,
    }
  }
  if (scan.status !== 'done' || scan.verdict === null) {
    return { title: checkingTitle(name), summary: 'The result appears when every page is checked.' }
  }
  if (scan.verdict === 'blocked') {
    // The scanner's reasons are fixed sentences ("The file is password protected."), never
    // document text.
    const reason = scan.rejected?.message || 'The file could not be opened safely.'
    return { title: TITLES.blocked, summary: `${reason} Nothing in ${name} was compared.` }
  }

  const total = scan.page_count ?? scan.pages.length
  const pagesWord = total === 1 ? 'its page' : `its ${total} pages`

  if (scan.verdict === 'passed') {
    return { title: TITLES.passed, summary: `${name} has no differences on ${pagesWord}. ${NOT_TRUE_NOTE}` }
  }

  // Needs review. Differences come first, then pages read unclearly, then pages that
  // could not be cross-checked, then checks that did not finish.
  const differences = scan.differences ?? scan.findings.length
  if (differences > 0) {
    const affected = scan.pages_affected ?? pagesWhere(scan.pages, (p) => p.differences > 0).length
    return {
      title: TITLES.differences,
      summary: `${name} has ${plural(differences, 'difference')}${onPages(affected, total)}.`,
    }
  }
  const unclear = pagesWhere(scan.pages, (p) => p.low_confidence)
  if (unclear.length) {
    return {
      title: TITLES.unclear,
      summary: `Check ${listPages(unclear)} of ${name} yourself before sending it to an AI.`,
    }
  }
  const unchecked = pagesWhere(scan.pages, (p) => isUnchecked(p) || p.cross_check === 'unsure_blank')
  if (unchecked.length) {
    if (pagesWhere(scan.pages, (p) => p.cross_check === 'partly').length === unchecked.length) {
      return {
        title: TITLES.unchecked,
        summary: `Words in a picture on ${listPages(unchecked)} of ${name} had no file text to compare with, so they were not cross-checked.`,
      }
    }
    return {
      title: TITLES.unchecked,
      summary: `${capitalize(listPages(unchecked))} of ${name} had no file text to compare with, so ${
        unchecked.length === 1 ? 'it was' : 'they were'
      } not cross-checked.`,
    }
  }
  const incomplete = pagesWhere(scan.pages, isIncomplete)
  return {
    title: TITLES.differences,
    summary: incomplete.length
      ? `Some checks could not finish on ${listPages(incomplete)} of ${name}.`
      : `Some checks on ${name} could not finish.`,
  }
}

/** Neutral notes under the differences: everything that needs review but is not a
 * difference. Never red (design.md section 8). */
export function reviewNotes(pages: readonly PageSummary[]): string[] {
  const notes: string[] = []
  const unchecked = pagesWhere(pages, (p) => p.cross_check === 'ocr_only')
  if (unchecked.length) {
    notes.push(`${capitalize(listPages(unchecked))} could only be read by eye: there is no file text to compare with.`)
  }
  const partly = pagesWhere(pages, (p) => p.cross_check === 'partly')
  if (partly.length) {
    notes.push(`Part of ${listPages(partly)} could only be read by eye: words in a picture have no file text to compare with.`)
  }
  const blank = pagesWhere(pages, (p) => p.cross_check === 'unsure_blank')
  if (blank.length) notes.push(`Could not confirm ${listPages(blank)} ${blank.length === 1 ? 'is' : 'are'} blank.`)
  const unclear = pagesWhere(pages, (p) => p.low_confidence)
  if (unclear.length) notes.push(`We couldn’t read ${listPages(unclear)} clearly.`)
  const incomplete = pagesWhere(pages, isIncomplete)
  if (incomplete.length) notes.push(`Some checks could not finish on ${listPages(incomplete)}.`)
  return notes
}

/** "The other 10 pages match.", "All 12 pages match.", or null when nothing to say. */
export function matchNote(pages: readonly PageSummary[]): string | null {
  const matching = pages.filter(isMatch).length
  if (matching === 0) return null
  if (matching === pages.length) {
    return pages.length === 1 ? 'The page and the file match.' : `All ${pages.length} pages match.`
  }
  const withDiffs = pages.filter((p) => p.differences > 0).length
  if (matching + withDiffs === pages.length) {
    return matching === 1 ? 'The other page matches.' : `The other ${matching} pages match.`
  }
  return `${plural(matching, 'other page')} ${matching === 1 ? 'matches' : 'match'}.`
}

/**
 * A difference card's one line on how (design.md section 7: the title, then one line on
 * how). The scanner's explanation can run to several sentences; the card shows the first.
 * A sentence ends at ".", "!" or "?" followed by a space and a capital, so "1,250.00" and
 * "(ActualText)" stay whole.
 */
export function howLine(explanation: string): string {
  const text = explanation.trim()
  const end = text.search(/[.!?](?=\s+["“(]?[A-Z])/)
  return end < 0 ? text : text.slice(0, end + 1)
}
