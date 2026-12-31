import { describe, expect, it } from 'vitest'
import { finding, listItem, page, safe, scan, twelvePageScan } from '../test/fixtures'
import { orderFindings, groupFindings, pageFor, stepFinding, boxesOn } from './findings'
import { differencesOnPages, filesNote, listPages, megabytes, plural } from './format'
import { boxViewBox, focusBox, inkBounds, placeWords, placedExtraction, textExtraction, unionBoxes } from './geometry'
import { isMatch, pageKind, pageLabel, pageTag } from './pages'
import { passwordRules, signInProblem, signUpProblem } from './passwords'
import { parseRoute, reportHref } from './route'
import { copyText, parseSafeText } from './safeText'
import { checkFile } from './submissions'
import { TITLES, howLine, matchNote, reportHeadline, reviewNotes } from './summary'
import { finishedTitle, limitsHint, positionText, resultOf, stepViews } from './views'

describe('format', () => {
  it('says what happens to the file, with the hours from the API', () => {
    expect(filesNote(24)).toBe('PDF not stored · pages deleted after 24 h')
    expect(filesNote(1.5)).toBe('PDF not stored · pages deleted after 1.5 h')
    expect(filesNote(null)).toBe('PDF not stored')
  })

  it('pluralizes', () => {
    expect(plural(1, 'difference')).toBe('1 difference')
    expect(plural(3, 'difference')).toBe('3 differences')
  })

  it('lists pages in words, with ranges for long runs', () => {
    expect(listPages([3])).toBe('page 3')
    expect(listPages([7, 3])).toBe('pages 3 and 7')
    expect(listPages([1, 2, 5])).toBe('pages 1, 2 and 5')
    expect(listPages(Array.from({ length: 30 }, (_, i) => i + 1))).toBe('pages 1–30')
    expect(listPages([1, 2, 3, 9])).toBe('pages 1–3 and 9')
  })

  it('writes the difference count with pages', () => {
    expect(differencesOnPages(3, 2, 12)).toBe('3 differences on 2 of 12 pages')
    expect(differencesOnPages(2, 1, 1)).toBe('2 differences')
  })

  it('writes megabytes', () => {
    expect(megabytes(10)).toBe('10 MB')
    expect(megabytes(4.5)).toBe('4.5 MB')
  })
})

describe('route', () => {
  it('reads the report id from the hash', () => {
    const id = '11111111-2222-4333-8444-555555555555'
    expect(parseRoute(reportHref(id))).toEqual({ name: 'report', id })
    expect(parseRoute('#/')).toEqual({ name: 'upload' })
    expect(parseRoute('')).toEqual({ name: 'upload' })
  })

  it('ignores anything that is not a scan id', () => {
    expect(parseRoute('#/scans/../../etc')).toEqual({ name: 'upload' })
    expect(parseRoute('#/scans/<script>')).toEqual({ name: 'upload' })
  })
})

describe('headlines', () => {
  it('passed says the page and file match, and not that it is true', () => {
    const h = reportHeadline(scan({ page_count: 12, pages: Array.from({ length: 12 }, (_, i) => page(i + 1)) }))
    expect(h.title).toBe(TITLES.passed)
    expect(h.summary).toBe('quarterly-report.pdf has no differences on its 12 pages. This doesn’t mean the content is true.')
  })

  it('differences answer first, with the count and pages', () => {
    const h = reportHeadline(twelvePageScan())
    expect(h.title).toBe('Don’t send this file to an AI yet')
    expect(h.summary).toBe('quarterly-report.pdf has 3 differences on 2 of its 12 pages.')
  })

  it('a one-page file leaves out the pages', () => {
    const h = reportHeadline(
      scan({ verdict: 'needs_review', differences: 2, pages_affected: 1, findings: [finding('a', [1]), finding('b', [1])] }),
    )
    expect(h.summary).toBe('quarterly-report.pdf has 2 differences.')
  })

  it('low OCR confidence lists the pages and is never a pass', () => {
    const h = reportHeadline(
      scan({ verdict: 'needs_review', page_count: 3, pages: [page(1), page(2, { low_confidence: true }), page(3)] }),
    )
    expect(h.title).toBe(TITLES.unclear)
    expect(h.summary).toContain('page 2')
  })

  it('pages that could not be cross-checked are named neutrally', () => {
    const h = reportHeadline(
      scan({
        verdict: 'needs_review',
        page_count: 2,
        pages: [page(1), page(2, { cross_check: 'ocr_only', note: 'Read by OCR only, not cross-checked.' })],
      }),
    )
    expect(h.title).toBe(TITLES.unchecked)
    expect(h.summary).toBe('Page 2 of quarterly-report.pdf had no file text to compare with, so it was not cross-checked.')
    expect(h.summary).not.toMatch(/attack|malicious/i)
  })

  it('blocked gives the reason', () => {
    const h = reportHeadline(
      scan({ verdict: 'blocked', pages: [], rejected: { code: 'encrypted', message: 'The file is password protected.' } }),
    )
    expect(h.title).toBe(TITLES.blocked)
    expect(h.summary).toContain('The file is password protected.')
  })

  it('failed and still checking never look like a pass', () => {
    expect(reportHeadline(scan({ status: 'failed', verdict: null })).title).toBe(TITLES.failed)
    const checking = reportHeadline(scan({ status: 'checking', step: 'ocr', verdict: null }))
    expect(checking.title).toBe('Checking quarterly-report.pdf')
    // A stale verdict on a running scan is ignored.
    expect(reportHeadline(scan({ status: 'checking', verdict: 'passed' })).title).toBe('Checking quarterly-report.pdf')
  })

  it('finished title on the upload panel', () => {
    expect(finishedTitle(twelvePageScan())).toBe('The file and the page disagree')
    expect(finishedTitle(scan())).toBe(TITLES.passed)
    expect(finishedTitle(scan({ status: 'failed', verdict: null }))).toBe(TITLES.failed)
  })
})

describe('notes', () => {
  it('counts only matching pages as matching', () => {
    expect(matchNote(twelvePageScan().pages)).toBe('The other 10 pages match.')
    const mixed = [page(1, { differences: 1 }), page(2, { cross_check: 'ocr_only' }), page(3), page(4)]
    expect(matchNote(mixed)).toBe('2 other pages match.')
    expect(matchNote([page(1, { low_confidence: true })])).toBeNull()
  })

  it('lists everything that needs review but is not a difference', () => {
    const notes = reviewNotes([
      page(1, { cross_check: 'partly' }),
      page(2, { cross_check: 'unsure_blank' }),
      page(3, { low_confidence: true }),
      page(4, { check_errors: [{ page: 4, check: 'fonts', error: 'ValueError' }] }),
    ])
    expect(notes).toEqual([
      'Part of page 1 could only be read by eye: words in a picture have no file text to compare with.',
      'Could not confirm page 2 is blank.',
      'We couldn’t read page 3 clearly.',
      'Some checks could not finish on page 4.',
    ])
  })
})

describe('pages with no file text', () => {
  it('says the whole page was read by eye', () => {
    expect(reviewNotes([page(1, { cross_check: 'ocr_only' })])).toEqual([
      'Page 1 could only be read by eye: there is no file text to compare with.',
    ])
  })
})

describe('pages', () => {
  it('only a fully checked page without differences is OK', () => {
    expect(pageTag(page(1))).toBe('OK')
    expect(isMatch(page(1))).toBe(true)
    expect(pageKind(page(1, { low_confidence: true }))).toBe('unclear')
    expect(pageKind(page(1, { compare_limit: true }))).toBe('incomplete')
    expect(pageTag(page(1, { cross_check: 'ocr_only' }))).toBe('not cross-checked')
    expect(pageTag(page(1, { cross_check: 'unsure_blank' }))).toBe('not cross-checked')
    expect(pageTag(page(1, { cross_check: 'blank' }))).toBe('OK')
  })

  it('differences win the tag, the label says everything', () => {
    const p = page(4, { differences: 2, cross_check: 'partly' })
    expect(pageTag(p)).toBe('2')
    expect(pageLabel(p)).toBe('Page 4, 2 differences, not cross-checked')
    expect(pageLabel(page(3))).toBe('Page 3, matches')
    expect(pageLabel(page(5, { differences: 1 }))).toBe('Page 5, 1 difference')
  })
})

describe('findings', () => {
  const f = [finding('c', [9]), finding('r', [2, 3, 5]), finding('a', [4]), finding('b', [4])]
  const ordered = orderFindings(f)

  it('orders by first page, keeping the scanner order on a page', () => {
    expect(ordered.map((x) => x.id)).toEqual(['r', 'a', 'b', 'c'])
  })

  it('groups by page; a repeated difference is one card', () => {
    const groups = groupFindings(ordered)
    expect(groups.map((g) => g.name)).toEqual(['Found on 3 pages', 'Page 4', 'Page 9'])
    expect(groups[1].findings.map((x) => x.id)).toEqual(['a', 'b'])
  })

  it('steps through all differences and wraps around', () => {
    expect(stepFinding(ordered, 'c', 9, 1)?.id).toBe('r')
    expect(stepFinding(ordered, 'r', 2, -1)?.id).toBe('c')
    expect(stepFinding(ordered, 'a', 4, 1)?.id).toBe('b')
  })

  it('without a selection, goes to the nearest difference from the page', () => {
    expect(stepFinding(ordered, null, 6, 1)?.id).toBe('c')
    expect(stepFinding(ordered, null, 6, -1)?.id).toBe('b')
    expect(stepFinding(ordered, null, 10, 1)?.id).toBe('r')
    expect(stepFinding([], null, 1, 1)).toBeNull()
  })

  it('opens the current page if a repeated difference is on it', () => {
    expect(pageFor(f[1], 3)).toBe(3)
    expect(pageFor(f[1], 9)).toBe(2)
  })

  it('skips boxes that are missing', () => {
    const x = finding('x', [1], { boxes: [{ page: 1, box: null }] })
    expect(boxesOn(x, 1)).toEqual([])
  })
})

describe('safe text marks', () => {
  it('parses uncertain and hard-to-see marks', () => {
    const segments = parseSafeText('Total [uncertain: 100 | 900] due [hard to see: tiny print] now')
    expect(segments).toEqual([
      { kind: 'text', text: 'Total ' },
      { kind: 'uncertain', first: '100', second: '900', raw: '[uncertain: 100 | 900]' },
      { kind: 'text', text: ' due ' },
      { kind: 'hard_to_see', text: 'tiny print', raw: '[hard to see: tiny print]' },
      { kind: 'text', text: ' now' },
    ])
  })

  it('keeps "(nothing)" as one reading', () => {
    expect(parseSafeText('[uncertain: (nothing) | words]')[0]).toMatchObject({ first: '(nothing)', second: 'words' })
  })

  it('copies all pages with the marks kept', () => {
    const text = copyText([
      safe(1, 'A [uncertain: 1 | 7]'),
      safe(2, 'Scanned words', { cross_checked: false }),
    ])
    expect(text).toBe('Page 1\nA [uncertain: 1 | 7]\n\nPage 2\nNot cross-checked\nScanned words')
  })
})

describe('geometry', () => {
  it('puts words of one line on one baseline and size', () => {
    const words = placeWords([
      { text: 'ace', bbox: { x0: 0, y0: 104, x1: 20, y1: 110 } },
      { text: 'Al', bbox: { x0: 30, y0: 100, x1: 40, y1: 110 } },
      { text: 'next', bbox: { x0: 0, y0: 130, x1: 30, y1: 140 } },
    ])
    expect(words[0].baseline).toBe(words[1].baseline)
    expect(words[0].size).toBe(words[1].size)
    expect(words[0].length).toBe(20)
    expect(words[2].baseline).toBe(140)
  })

  it('drops empty words and keeps the extractor order', () => {
    const words = placeWords([
      { text: ' ', bbox: { x0: 0, y0: 0, x1: 5, y1: 5 } },
      { text: 'b', bbox: { x0: 10, y0: 50, x1: 15, y1: 60 } },
      { text: 'a', bbox: { x0: 10, y0: 0, x1: 15, y1: 10 } },
    ])
    expect(words.map((w) => w.text)).toEqual(['b', 'a'])
  })

  it('prefers pypdfium2 words, and falls back to plain text', () => {
    const pdfium = { page: 1, extractor: 'pypdfium2' as const, text: 'x', words: [{ text: 'x', bbox: { x0: 0, y0: 0, x1: 1, y1: 1 } }], error: null }
    const pypdf = { page: 1, extractor: 'pypdf' as const, text: 'y', words: null, error: null }
    expect(placedExtraction([pypdf, pdfium])?.extractor).toBe('pypdfium2')
    expect(placedExtraction([pypdf])).toBeNull()
    expect(textExtraction([pypdf])?.text).toBe('y')
  })
})

describe('views', () => {
  it('shows real progress on the working step', () => {
    const steps = stepViews({ status: 'checking', step: 'ocr', pages_done: 6, pages_total: 30, page_count: 30 })
    expect(steps.map((s) => s.status)).toEqual(['Done', 'Done', 'Working, page 7 of 30', 'Waiting'])
    expect(steps[2].label).toBe('Reading all 30 pages by eye')
  })

  it('marks where a failed check stopped', () => {
    const steps = stepViews({ status: 'failed', step: 'reading', pages_done: 0, pages_total: 3, page_count: null })
    expect(steps.map((s) => s.status)).toEqual(['Done', 'Stopped', 'Waiting', 'Waiting'])
  })

  it('treats saving as the end of comparing, and done as all done', () => {
    expect(stepViews({ status: 'checking', step: 'saving', pages_done: 1, pages_total: 1, page_count: 1 })[3].status).toBe('Working…')
    expect(stepViews({ status: 'done', step: 'done', pages_done: 1, pages_total: 1, page_count: 1 }).every((s) => s.status === 'Done')).toBe(true)
  })

  it('writes the limits hint and slider position', () => {
    expect(limitsHint({ max_file_mb: 10, max_file_bytes: 1, max_pages: 30, file_retention_hours: 24 })).toBe('10 MB and 30 pages at most.')
    expect(limitsHint(null)).toBe('')
    expect(positionText(36)).toBe('36% page, 64% file')
  })

  it('earlier checks: red only for differences, green only for a match', () => {
    expect(resultOf(listItem())).toEqual({ text: '3 differences on 2 of 12 pages', tone: 'diff' })
    expect(resultOf(listItem({ verdict: 'passed', differences: 0 }))).toEqual({ text: 'Page and file match', tone: 'match' })
    expect(resultOf(listItem({ differences: 0 })).tone).toBe('neutral')
    expect(resultOf(listItem({ status: 'checking', verdict: null })).text).toBe('Still checking')
    expect(resultOf(listItem({ status: 'failed', verdict: null })).tone).toBe('neutral')
    expect(resultOf(listItem({ verdict: 'blocked' })).tone).toBe('neutral')
  })
})

describe('file check before upload', () => {
  const file = (name: string, type: string, size: number) => new File([new Uint8Array(size)], name, { type })

  it('accepts a PDF within the limit', () => {
    expect(checkFile(file('a.pdf', 'application/pdf', 10), 100, '1 MB')).toBeNull()
    expect(checkFile(file('A.PDF', '', 10), 100, '1 MB')).toBeNull()
  })

  it('refuses other files, empty files and files over the limit', () => {
    expect(checkFile(file('a.png', 'image/png', 10), 100, '1 MB')).toMatch(/isn’t a PDF/)
    expect(checkFile(file('a.pdf', 'application/pdf', 0), 100, '1 MB')).toBe('This file is empty.')
    expect(checkFile(file('a.pdf', 'application/pdf', 101), 100, '10 MB')).toBe('This file is larger than 10 MB.')
  })
})

describe('zoom to the content (design.md section 7)', () => {
  const LETTER = { width_pt: 612, height_pt: 792 }

  it('finds the drawn part of a page image, in page units', () => {
    // 10 x 10 white pixels with two dark ones at (2, 3) and (6, 7)
    const data = new Uint8ClampedArray(10 * 10 * 4).fill(255)
    for (const [x, y] of [[2, 3], [6, 7]]) data.set([20, 20, 20, 255], (y * 10 + x) * 4)
    expect(inkBounds(data, 10, 10, { width_pt: 100, height_pt: 200 })).toEqual({ x0: 20, y0: 60, x1: 70, y1: 160 })
  })

  it('ignores near-white and transparent pixels, and says null for a blank page', () => {
    const data = new Uint8ClampedArray(4 * 4 * 4).fill(255)
    data.set([250, 250, 250, 255], 0) // near white
    data.set([0, 0, 0, 0], 4) // transparent black
    expect(inkBounds(data, 4, 4, LETTER)).toBeNull()
  })

  it('joins boxes, and has nothing to join when empty', () => {
    expect(unionBoxes([{ x0: 10, y0: 20, x1: 30, y1: 40 }, { x0: 5, y0: 25, x1: 50, y1: 35 }])).toEqual({ x0: 5, y0: 20, x1: 50, y1: 40 })
    expect(unionBoxes([])).toBeNull()
  })

  it('shows the whole page when there is nothing to go by', () => {
    expect(focusBox(LETTER, [])).toEqual({ x0: 0, y0: 0, x1: 612, y1: 792 })
  })

  it('crops a page of text to the text plus a margin, so the words come out larger', () => {
    const crop = focusBox(LETTER, [{ x0: 72, y0: 72, x1: 540, y1: 400 }])
    const m = 0.04 * 612
    expect(crop.x0).toBeCloseTo(72 - m)
    expect(crop.x1).toBeCloseTo(540 + m)
    expect(crop.y0).toBeCloseTo(72 - m)
    expect(crop.y1).toBeCloseTo(400 + m)
    expect(boxViewBox({ x0: 1, y0: 2, x1: 11, y1: 22 })).toBe('1 2 10 20')
  })

  it('never blows one short line up past 60% of the page width or into a thin strip', () => {
    const crop = focusBox(LETTER, [{ x0: 100, y0: 200, x1: 180, y1: 212 }])
    expect(crop.x1 - crop.x0).toBeCloseTo(0.6 * 612)
    expect((crop.x1 - crop.x0) / (crop.y1 - crop.y0)).toBeLessThanOrEqual(1.6 + 1e-9)
    // still contains the line, and stays on the page
    expect(crop.x0).toBeLessThanOrEqual(100)
    expect(crop.x1).toBeGreaterThanOrEqual(180)
    expect(crop.y0).toBeLessThanOrEqual(200)
    expect(crop.y1).toBeGreaterThanOrEqual(212)
    expect(crop.x0).toBeGreaterThanOrEqual(0)
  })

  it('keeps everything flagged in view, and clamps boxes that run off the page', () => {
    const crop = focusBox(LETTER, [
      { x0: 72, y0: 72, x1: 300, y1: 100 },
      { x0: 400, y0: 700, x1: 900, y1: 760 }, // a difference partly off the page
    ])
    expect(crop.x0).toBeLessThanOrEqual(72)
    expect(crop.y1).toBeGreaterThanOrEqual(760)
    expect(crop.x1).toBeLessThanOrEqual(612)
    expect(crop.y1).toBeLessThanOrEqual(792)
  })
})

describe('difference cards: one line on how (design.md section 7)', () => {
  it('keeps the first sentence', () => {
    expect(
      howLine(
        'A program reading this file gets words that a person looking at the page never sees. Numbers, dates, negations and approve or reject words can reverse the meaning.',
      ),
    ).toBe('A program reading this file gets words that a person looking at the page never sees.')
  })

  it('does not split inside numbers or brackets', () => {
    expect(howLine('This place carries a hidden label (ActualText). Programs use it.')).toBe(
      'This place carries a hidden label (ActualText).',
    )
    expect(howLine('The total changes from 1,250.00 to 7,250.00 here.')).toBe('The total changes from 1,250.00 to 7,250.00 here.')
  })

  it('keeps a text with one sentence, or none, as it is', () => {
    expect(howLine('The font draws one word and stores another.')).toBe('The font draws one word and stores another.')
    expect(howLine('  no full stop ')).toBe('no full stop')
  })
})

describe('password rules (the same list the server checks)', () => {
  const met = (password: string, email = 'ana@example.com') =>
    Object.fromEntries(passwordRules(password, email).map((r) => [r.id, r.met]))

  it('ticks each rule on its own', () => {
    expect(met('')).toEqual({ length: false, letter: false, number: false, email: false })
    expect(met('abcdefgh')).toEqual({ length: true, letter: true, number: false, email: true })
    expect(met('12345678')).toEqual({ length: true, letter: false, number: true, email: true })
    expect(met('harbor lights 42')).toEqual({ length: true, letter: true, number: true, email: true })
    expect(met('ß9')).toMatchObject({ letter: true, number: true }) // letters beyond A-Z count
  })

  it('refuses the email itself as the password, in any case', () => {
    expect(met('Ana1@Example.com', 'ana1@example.com').email).toBe(false)
  })

  it('says what stops sign-up, in order, and nothing once everything is right', () => {
    expect(signUpProblem('nope', 'x', 'x')).toBe('Enter your email address.')
    expect(signUpProblem('a@b.co', '', '')).toBe('Enter a password.')
    expect(signUpProblem('a@b.co', 'short1', 'short1')).toBe('The password does not meet every rule yet.')
    expect(signUpProblem('a@b.co', 'harbor lights 42', 'harbor lights 4')).toBe('The two passwords do not match.')
    expect(signUpProblem('a@b.co', 'x1'.repeat(70), 'x1'.repeat(70))).toBe('Use a password of at most 128 characters.')
    expect(signUpProblem(' a@b.co ', 'harbor lights 42', 'harbor lights 42')).toBeNull()
  })

  it('sign-in only asks for an email and a password (older accounts still get in)', () => {
    expect(signInProblem('', 'x')).toBe('Enter your email address.')
    expect(signInProblem('a@b.co', '')).toBe('Enter your password.')
    expect(signInProblem('a@b.co', 'short')).toBeNull()
  })
})
