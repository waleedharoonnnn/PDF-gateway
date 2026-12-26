import { useState, type CSSProperties } from 'react'
import { api } from '../api/client'
import { usePageText } from '../api/hooks'
import type { BBox, FilesState, Finding, PageSummary } from '../api/schema'
import ui from '../components/ui.module.css'
import { boxesOn } from '../lib/findings'
import { boxViewBox, focusBox, grow, inkBounds, overlaps, placeWords, placedExtraction, textExtraction } from '../lib/geometry'
import { positionText } from '../lib/views'
import styles from './SliderView.module.css'

const INK_SAMPLE_PX = 300 // the page image is scanned for ink at this width

/** The drawn part of a loaded page image, as fractions of the page (0 to 1). Null when
 * the browser cannot read the pixels; the crop then goes by the words alone. */
function inkOf(img: HTMLImageElement): BBox | null {
  try {
    const w = Math.min(INK_SAMPLE_PX, img.naturalWidth)
    const h = Math.max(1, Math.round((img.naturalHeight * w) / Math.max(1, img.naturalWidth)))
    const canvas = document.createElement('canvas')
    canvas.width = w
    canvas.height = h
    const ctx = canvas.getContext('2d', { willReadFrequently: true })
    if (!ctx || w < 1) return null
    ctx.drawImage(img, 0, 0, w, h)
    return inkBounds(ctx.getImageData(0, 0, w, h).data, w, h, { width_pt: 1, height_pt: 1 })
  } catch {
    return null
  }
}

interface Mark {
  id: string
  box: BBox
  selected: boolean
}

function marksOn(findings: readonly Finding[], page: number, selectedId: string | null): Mark[] {
  return findings.flatMap((f) => boxesOn(f, page).map((box) => ({ id: f.id, box, selected: f.id === selectedId })))
}

// Strokes are in screen pixels (non-scaling), sizes from design.md section 7.
function PageMarks({ marks, unchecked }: { marks: Mark[]; unchecked: BBox[] }) {
  const ordered = [...marks].sort((a, b) => Number(a.selected) - Number(b.selected))
  return (
    <>
      {unchecked.map((b, i) => (
        <rect
          key={'u' + i}
          x={b.x0}
          y={b.y0}
          width={b.x1 - b.x0}
          height={b.y1 - b.y0}
          fill="none"
          stroke="var(--line-bg)"
          strokeWidth={2}
          strokeDasharray="6 4"
          vectorEffect="non-scaling-stroke"
          data-mark="unchecked"
        />
      ))}
      {ordered.map((m, i) => {
        const b = grow(m.box, 2)
        return (
          <rect
            key={m.id + i}
            x={b.x0}
            y={b.y0}
            width={b.x1 - b.x0}
            height={b.y1 - b.y0}
            rx={2}
            fill="none"
            stroke={m.selected ? 'var(--diff-line)' : 'var(--diff-soft)'}
            strokeWidth={m.selected ? 3 : 2}
            vectorEffect="non-scaling-stroke"
            data-mark={m.selected ? 'selected' : 'difference'}
          />
        )
      })}
    </>
  )
}

function FileMarks({ marks }: { marks: Mark[] }) {
  return (
    <>
      {marks.map((m, i) => {
        const b = grow(m.box, 1.5)
        return (
          <rect
            key={m.id + i}
            x={b.x0}
            y={b.y0}
            width={b.x1 - b.x0}
            height={b.y1 - b.y0}
            rx={2}
            fill="var(--diff)"
            stroke={m.selected ? 'var(--file-text)' : 'none'}
            strokeWidth={3}
            vectorEffect="non-scaling-stroke"
            data-mark={m.selected ? 'selected' : 'difference'}
          />
        )
      })}
    </>
  )
}

export interface SliderViewProps {
  scanId: string
  page: PageSummary
  findings: Finding[] // the differences on this page
  selectedId: string | null
  files: FilesState
  pos: number
  onPos: (pos: number) => void
}

export function SliderView({ scanId, page, findings, selectedId, files, pos, onPos }: SliderViewProps) {
  const available = files === 'available'
  const { text, error } = usePageText(scanId, page.page, available)
  type ImageState = { key: string; loaded: boolean; failed: boolean; ratio: number | null; ink: BBox | null }
  const blankImage = (key: string): ImageState => ({ key, loaded: false, failed: false, ratio: null, ink: null })
  const [imageState, setImageState] = useState<ImageState>(blankImage(''))
  const imageKey = `${scanId}/${page.page}`
  const image: ImageState = imageState.key === imageKey ? imageState : blankImage(imageKey)

  const note =
    page.note && page.cross_check !== 'checked' && page.cross_check !== 'blank' ? (
      <p className={styles.note}>
        <span className={styles.dot} aria-hidden="true" />
        {page.note}
      </p>
    ) : null

  if (!available) {
    return (
      <div className={styles.wrap}>
        {note}
        <div className={styles.gone} role="note">
          <p>
            {files === 'expired'
              ? 'The page images were deleted after 24 hours. The differences and the text below are still here.'
              : 'The page images are not available for this check.'}
          </p>
        </div>
      </div>
    )
  }

  const marks = text ? marksOn(findings, page.page, selectedId) : []
  // Zoom to the content once the image is in (or failed): its ink, every word, every mark.
  const settled = image.loaded || image.failed
  const crop =
    text && settled
      ? focusBox(text, [
          ...(image.ink
            ? [{ x0: image.ink.x0 * text.width_pt, y0: image.ink.y0 * text.height_pt, x1: image.ink.x1 * text.width_pt, y1: image.ink.y1 * text.height_pt }]
            : []),
          ...text.extractions.flatMap((e) => (e.words ?? []).map((w) => w.bbox)),
          ...marks.map((m) => m.box),
          ...page.unchecked_boxes,
        ])
      : text
        ? { x0: 0, y0: 0, x1: text.width_pt, y1: text.height_pt }
        : null
  const ratio = crop ? (crop.x1 - crop.x0) / (crop.y1 - crop.y0) : (image.ratio ?? 8.5 / 11)
  const sheetStyle = { aspectRatio: String(ratio), '--ratio': String(ratio) } as CSSProperties
  // The page image, scaled and moved so the crop fills the sheet.
  const imageStyle: CSSProperties = {}
  if (crop && text) {
    const cw = crop.x1 - crop.x0
    const ch = crop.y1 - crop.y0
    imageStyle.width = `${(text.width_pt / cw) * 100}%`
    imageStyle.height = `${(text.height_pt / ch) * 100}%`
    imageStyle.left = `${(-crop.x0 / cw) * 100}%`
    imageStyle.top = `${(-crop.y0 / ch) * 100}%`
  }
  const box = crop ? boxViewBox(crop) : undefined
  const placed = text ? placedExtraction(text.extractions) : null
  const words = placed?.words ? placeWords(placed.words) : []
  const plain = text && !placed ? textExtraction(text.extractions) : null
  const inMark = (box: BBox) => marks.some((m) => overlaps(grow(m.box, 0.5), box))

  let fileContent
  if (error) {
    fileContent = <p className={`${styles.message} ${styles.fileMessage}`}>The file’s words for this page could not be loaded.</p>
  } else if (!text) {
    fileContent = <p className={`${styles.message} ${styles.fileMessage}`}>Loading what the file says…</p>
  } else if (words.length > 0) {
    fileContent = (
      <svg className={styles.overlay} viewBox={box} preserveAspectRatio="none" role="img" aria-label={`What the file says on page ${page.page}`}>
        <FileMarks marks={marks} />
        <g className={styles.words}>
          {words.map((w) => (
            <text
              key={w.key}
              x={w.x}
              y={w.baseline}
              fontSize={w.size}
              textLength={w.length}
              lengthAdjust="spacingAndGlyphs"
              fill={inMark(w.box) ? '#FFFFFF' : 'var(--file-text)'}
            >
              {w.text}
            </text>
          ))}
        </g>
      </svg>
    )
  } else if (plain) {
    fileContent = (
      <>
        <svg className={styles.overlay} viewBox={box} preserveAspectRatio="none" aria-hidden="true">
          <FileMarks marks={marks} />
        </svg>
        <p className={styles.plainText}>{plain.text}</p>
      </>
    )
  } else {
    fileContent = (
      <>
        <svg className={styles.overlay} viewBox={box} preserveAspectRatio="none" aria-hidden="true">
          <FileMarks marks={marks} />
        </svg>
        <p className={`${styles.message} ${styles.fileMessage}`}>The file has no text on this page.</p>
      </>
    )
  }

  return (
    <div className={styles.wrap}>
      {note}
      <div className={styles.doc}>
        <div className={styles.side}>
          <div className={styles.label}>What you see</div>
          <div className={styles.sheet} style={sheetStyle}>
            {image.failed && (
              <p className={`${styles.message} ${styles.pageMessage}`}>This page image could not be loaded.</p>
            )}
            {!image.failed && !image.loaded && (
              <p className={`${styles.message} ${styles.pageMessage}`}>Loading the page…</p>
            )}
            {!image.failed && (
              <img
                key={imageKey}
                className={styles.image}
                style={imageStyle}
                src={api.pageImageUrl(scanId, page.page)}
                alt={`Page ${page.page} as it is drawn`}
                decoding="async"
                onLoad={(event) => {
                  const img = event.currentTarget
                  const ratio = img.naturalHeight > 0 ? img.naturalWidth / img.naturalHeight : null
                  setImageState({ key: imageKey, loaded: true, failed: false, ratio, ink: inkOf(img) })
                }}
                onError={() => setImageState({ ...blankImage(imageKey), failed: true })}
              />
            )}
            {text && (
              <svg className={styles.overlay} viewBox={box} preserveAspectRatio="none" aria-hidden="true">
                <PageMarks marks={marks} unchecked={page.unchecked_boxes} />
              </svg>
            )}
          </div>
        </div>
        <div className={`${styles.side} ${styles.fileSide}`} style={{ clipPath: `inset(0 0 0 ${pos}%)` }}>
          <div className={styles.fileLabel}>What the file says</div>
          <div className={`${styles.sheet} ${styles.fileSheet}`} style={sheetStyle}>
            {fileContent}
          </div>
        </div>
        <div className={styles.divider} style={{ left: `${pos}%` }} aria-hidden="true" />
      </div>
      <div className={styles.controls}>
        <label htmlFor="xray" className={styles.controlLabel}>
          Slide to look underneath
        </label>
        <input
          id="xray"
          className={styles.range}
          type="range"
          min={0}
          max={100}
          value={pos}
          aria-valuetext={positionText(pos)}
          onChange={(event) => onPos(Number(event.target.value))}
        />
        <button type="button" className={`${ui.button} ${ui.secondary}`} onClick={() => onPos(100)}>
          Page only
        </button>
        <button type="button" className={`${ui.button} ${ui.primary}`} onClick={() => onPos(0)}>
          File only
        </button>
      </div>
    </div>
  )
}
