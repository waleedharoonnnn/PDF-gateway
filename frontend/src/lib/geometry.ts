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
