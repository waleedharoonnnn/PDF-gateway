// View helpers shared by components and tests (kept out of component files so Vite's
// fast refresh keeps working).
import type { Limits, ScanDetail, ScanListItem, ScanStepName } from '../api/schema'
import { differencesOnPages, megabytes } from './format'
import { TITLES, reportHeadline } from './summary'

// --- Slider -------------------------------------------------------------------------

export const START_POS = 36

export function positionText(pos: number): string {
  return `${pos}% page, ${100 - pos}% file`
}

// --- Checking steps (design.md section 7) --------------------------------------------

const STEP_INDEX: Record<ScanStepName, number> = {
  queued: -1,
  opening: 0,
  reading: 1,
  ocr: 2,
  comparing: 3,
  saving: 3, // saving the report is the end of comparing
  done: 4,
}

function eyeLabel(pages: number): string {
  if (pages === 1) return 'Reading the page by eye'
  if (pages > 1) return `Reading all ${pages} pages by eye`
  return 'Reading all pages by eye'
}

export interface StepView {
  label: string
  status: string
  started: boolean
}

export type Progress = Pick<ScanDetail, 'status' | 'step' | 'pages_done' | 'pages_total' | 'page_count'>

export function stepViews(scan: Progress): StepView[] {
  const pages = scan.page_count ?? scan.pages_total
  const labels = ['Opening it safely', 'Reading the file’s text', eyeLabel(pages), 'Comparing the two']
  const current = scan.status === 'done' ? 4 : STEP_INDEX[scan.step]
  const failed = scan.status === 'failed'
  return labels.map((label, i) => {
    let status = 'Waiting'
    if (i < current) status = 'Done'
    else if (i === current) {
      const showPages = (scan.step === 'reading' || scan.step === 'ocr') && scan.pages_total > 0
      status = failed
        ? 'Stopped'
        : showPages
          ? `Working, page ${Math.min(scan.pages_done + 1, scan.pages_total)} of ${scan.pages_total}`
          : 'Working…'
    }
    return { label, status, started: i <= current }
  })
}

/** Shown before the upload has answered: the first step is working. */
export function startingProgress(): Progress {
  return { status: 'checking', step: 'opening', pages_done: 0, pages_total: 0, page_count: null }
}

// --- Upload panel ---------------------------------------------------------------------

export function limitsHint(limits: Limits | null): string {
  if (!limits) return ''
  return `${megabytes(limits.max_file_mb)} and ${limits.max_pages} pages at most.`
}

export function finishedTitle(scan: ScanDetail): string {
  if (scan.status === 'failed') return TITLES.failed
  if (scan.verdict === 'needs_review' && (scan.differences ?? 0) > 0) return 'The file and the page disagree'
  return reportHeadline(scan).title
}

// --- Checked earlier ------------------------------------------------------------------

export type Tone = 'diff' | 'match' | 'neutral'

/** One line per earlier check. Red only for differences, green only for a match, and
 * neither without words (design.md section 2). */
export function resultOf(scan: ScanListItem): { text: string; tone: Tone } {
  if (scan.status === 'queued' || scan.status === 'checking') return { text: 'Still checking', tone: 'neutral' }
  if (scan.status === 'failed') return { text: 'Stopped before it finished', tone: 'neutral' }
  switch (scan.verdict) {
    case 'passed':
      return { text: 'Page and file match', tone: 'match' }
    case 'blocked':
      return { text: 'Couldn’t be checked safely', tone: 'neutral' }
    case 'needs_review': {
      const differences = scan.differences ?? 0
      if (differences > 0) {
        return {
          text: differencesOnPages(differences, scan.pages_affected ?? 0, scan.page_count ?? 0),
          tone: 'diff',
        }
      }
      return { text: 'Needs your review', tone: 'neutral' }
    }
    default:
      return { text: 'Still checking', tone: 'neutral' }
  }
}

// --- The four tricks (docs/project-context.md section 4) -----------------------------
// Fixed explanatory text, not sample data: it describes what the checker catches.

export const TRICKS = [
  { id: 'font', name: 'Swapped font', page: 'APPROVED', file: 'DECLINED' },
  { id: 'order', name: 'Shuffled letters', page: 'UNTIED', file: 'UNITED' },
  { id: 'label', name: 'False label', page: '100.00 USD', file: '900.00 USD' },
  { id: 'ghost', name: 'Invisible line', page: 'REJECT', file: 'REJECT + "changed to ACCEPT"' },
] as const
