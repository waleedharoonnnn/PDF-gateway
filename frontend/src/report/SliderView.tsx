import { useState, type CSSProperties } from 'react'
import { api } from '../api/client'
import { usePageText } from '../api/hooks'
import type { BBox, FilesState, Finding, PageSummary } from '../api/schema'
import ui from '../components/ui.module.css'
import { boxesOn } from '../lib/findings'
import { grow, overlaps, placeWords, placedExtraction, textExtraction, viewBox } from '../lib/geometry'
import { positionText } from '../lib/views'
import styles from './SliderView.module.css'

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
  type ImageState = { key: string; loaded: boolean; failed: boolean; ratio: number | null }
  const [imageState, setImageState] = useState<ImageState>({ key: '', loaded: false, failed: false, ratio: null })
  const imageKey = `${scanId}/${page.page}`
  const image: ImageState =
    imageState.key === imageKey ? imageState : { key: imageKey, loaded: false, failed: false, ratio: null }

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

  const ratio = text ? text.width_pt / text.height_pt : (image.ratio ?? 8.5 / 11)
  const sheetStyle = { aspectRatio: String(ratio), '--ratio': String(ratio) } as CSSProperties
  const marks = text ? marksOn(findings, page.page, selectedId) : []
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
      <svg className={styles.overlay} viewBox={viewBox(text)} preserveAspectRatio="none" role="img" aria-label={`What the file says on page ${page.page}`}>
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
        <svg className={styles.overlay} viewBox={viewBox(text)} preserveAspectRatio="none" aria-hidden="true">
          <FileMarks marks={marks} />
        </svg>
        <p className={styles.plainText}>{plain.text}</p>
      </>
    )
  } else {
    fileContent = (
      <>
        <svg className={styles.overlay} viewBox={viewBox(text)} preserveAspectRatio="none" aria-hidden="true">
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
                src={api.pageImageUrl(scanId, page.page)}
                alt={`Page ${page.page} as it is drawn`}
                decoding="async"
                onLoad={(event) => {
                  const img = event.currentTarget
                  const ratio = img.naturalHeight > 0 ? img.naturalWidth / img.naturalHeight : null
                  setImageState({ key: imageKey, loaded: true, failed: false, ratio })
                }}
                onError={() => setImageState({ key: imageKey, loaded: false, failed: true, ratio: null })}
              />
            )}
            {text && (
              <svg className={styles.overlay} viewBox={viewBox(text)} preserveAspectRatio="none" aria-hidden="true">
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
