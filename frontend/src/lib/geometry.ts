import type { BBox, PageExtraction, PageText, Word } from '../api/schema'

// Boxes from the scanner are PDF points from the top left of the displayed page, the same
// frame as the page image. The slider draws both sides in one SVG coordinate system in
// points (viewBox = page size), so words and rings scale with the image.

export function viewBox(page: Pick<PageText, 'width_pt' | 'height_pt'>): string {
  return `0 0 ${page.width_pt} ${page.height_pt}`
}

export function grow(box: BBox, by: number): BBox {
  return { x0: box.x0 - by, y0: box.y0 - by, x1: box.x1 + by, y1: box.y1 + by }
}

export function overlaps(a: BBox, b: BBox): boolean {
  return a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1
}

export function width(box: BBox): number {
  return Math.max(0, box.x1 - box.x0)
}

export function height(box: BBox): number {
  return Math.max(0, box.y1 - box.y0)
}

/** The extraction to place on the file side: pypdfium2 has character positions; any other
 * extraction with words is the fallback. Null when no extractor gave positions. */
export function placedExtraction(extractions: readonly PageExtraction[]): PageExtraction | null {
  const withWords = extractions.filter((e) => e.words !== null && e.words.length > 0)
  return withWords.find((e) => e.extractor === 'pypdfium2') ?? withWords[0] ?? null
}

/** The extraction whose plain text is shown when no positions exist. */
export function textExtraction(extractions: readonly PageExtraction[]): PageExtraction | null {
  return (
    extractions.find((e) => e.extractor === 'pypdfium2' && e.text.trim()) ??
    extractions.find((e) => e.text.trim()) ??
    null
  )
}

export interface PlacedWord {
  key: string
  text: string
  x: number
  baseline: number
  size: number
  length: number
  box: BBox
}

const MIN_SIZE_PT = 1
// A line's tallest glyph box (ascender to descender) is about 80% of the font size.
const GLYPH_TO_EM = 1.25

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[Math.floor(sorted.length / 2)]
}

/**
 * Where to draw each word. pypdfium2's boxes are tight to the glyphs, so "ace" is shorter
 * than "Al": words are grouped into lines by vertical overlap, and each line gets one
 * font size (its tallest word) and one baseline (the most common glyph bottom, so a
 * descender does not drag it down). The text is squeezed or stretched to its box width.
 */
export function placeWords(words: readonly Word[]): PlacedWord[] {
  const usable = words.filter((w) => w.text.trim() !== '' && width(w.bbox) > 0)
  const lines: Word[][] = []
  for (const word of [...usable].sort((a, b) => a.bbox.y0 - b.bbox.y0 || a.bbox.x0 - b.bbox.x0)) {
    const mid = (word.bbox.y0 + word.bbox.y1) / 2
    const line = lines.find((l) => {
      const top = Math.min(...l.map((w) => w.bbox.y0))
      const bottom = Math.max(...l.map((w) => w.bbox.y1))
      return mid >= top && mid <= bottom
    })
    if (line) line.push(word)
    else lines.push([word])
  }
  const placed = new Map<Word, PlacedWord>()
  for (const line of lines) {
    const size = Math.max(MIN_SIZE_PT, ...line.map((w) => height(w.bbox))) * GLYPH_TO_EM
    const baseline = median(line.map((w) => w.bbox.y1))
    for (const w of line) {
      placed.set(w, { key: '', text: w.text, x: w.bbox.x0, baseline, size, length: width(w.bbox), box: w.bbox })
    }
  }
  // Keep the extractor's order (it is also the reading order screen readers get).
  return usable.map((w, i) => ({ ...(placed.get(w) as PlacedWord), key: String(i) }))
}

// The slider zooms to the part of the page that has something on it (design.md section 7:
// the design fills its box with readable text). The crop is the union of what is drawn on
// the page image (ink), every word the file has, and every difference, plus a margin, so
// nothing visible and nothing flagged is ever cut off. Both sides use the same crop.

const INK_LEVEL = 245 // a pixel darker than this (0-255) counts as drawn
const MARGIN = 0.04 // of the page width, around the content
const MIN_WIDTH = 0.6 // of the page width, so one short line is not blown up
const MAX_RATIO = 1.6 // width / height, so one wide line does not become a thin strip

/** The drawn part of a page image, in points, from RGBA pixels. Null for a blank page. */
export function inkBounds(
  data: Uint8ClampedArray,
  pxWidth: number,
  pxHeight: number,
  page: Pick<PageText, 'width_pt' | 'height_pt'>,
): BBox | null {
  let left = pxWidth
  let top = pxHeight
  let right = -1
  let bottom = -1
  for (let y = 0; y < pxHeight; y++) {
    for (let x = 0; x < pxWidth; x++) {
      const i = (y * pxWidth + x) * 4
      if (data[i + 3] < 16) continue // transparent
      const level = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2]
      if (level >= INK_LEVEL) continue
      if (x < left) left = x
      if (x > right) right = x
      if (y < top) top = y
      if (y > bottom) bottom = y
    }
  }
  if (right < 0) return null
  const sx = page.width_pt / pxWidth
  const sy = page.height_pt / pxHeight
  return { x0: left * sx, y0: top * sy, x1: (right + 1) * sx, y1: (bottom + 1) * sy }
}

export function unionBoxes(boxes: readonly BBox[]): BBox | null {
  const real = boxes.filter((b) => width(b) > 0 || height(b) > 0)
  if (real.length === 0) return null
  return {
    x0: Math.min(...real.map((b) => b.x0)),
    y0: Math.min(...real.map((b) => b.y0)),
    x1: Math.max(...real.map((b) => b.x1)),
    y1: Math.max(...real.map((b) => b.y1)),
  }
}

/** Widen [lo, hi] to at least `size` around its middle, kept inside [0, limit]. */
function widen(lo: number, hi: number, size: number, limit: number): [number, number] {
  if (hi - lo >= size) return [lo, hi]
  const mid = (lo + hi) / 2
  let a = mid - size / 2
  let b = mid + size / 2
  if (a < 0) [a, b] = [0, size]
  if (b > limit) [a, b] = [limit - size, limit]
  return [Math.max(0, a), Math.min(limit, b)]
}

/** The part of the page to show: the content plus a margin, inside the page. The whole page
 * when there is nothing to go by. */
export function focusBox(page: Pick<PageText, 'width_pt' | 'height_pt'>, content: readonly BBox[]): BBox {
  const W = page.width_pt
  const H = page.height_pt
  const whole = { x0: 0, y0: 0, x1: W, y1: H }
  const inside = content
    .map((b) => ({ x0: Math.max(0, b.x0), y0: Math.max(0, b.y0), x1: Math.min(W, b.x1), y1: Math.min(H, b.y1) }))
    .filter((b) => b.x1 > b.x0 && b.y1 > b.y0)
  const union = unionBoxes(inside)
  if (!union) return whole
  const m = MARGIN * W
  let [x0, x1] = [Math.max(0, union.x0 - m), Math.min(W, union.x1 + m)]
  let [y0, y1] = [Math.max(0, union.y0 - m), Math.min(H, union.y1 + m)]
  ;[x0, x1] = widen(x0, x1, Math.min(W, MIN_WIDTH * W), W)
  ;[y0, y1] = widen(y0, y1, Math.min(H, (x1 - x0) / MAX_RATIO), H)
  return { x0, y0, x1, y1 }
}

export function boxViewBox(box: BBox): string {
  return `${box.x0} ${box.y0} ${width(box)} ${height(box)}`
}
