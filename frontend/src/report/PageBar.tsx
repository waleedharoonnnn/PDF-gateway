import type { PageSummary } from '../api/schema'
import ui from '../components/ui.module.css'
import { pageKind, pageLabel, pageTag } from '../lib/pages'
import styles from './PageBar.module.css'

function PageButton({ page, current, onGo }: { page: PageSummary; current: boolean; onGo: () => void }) {
  const kind = pageKind(page)
  const tag = pageTag(page)
  let tagNode
  if (kind === 'diff') tagNode = <span className={`${styles.tag} ${styles.diff}`}>{tag}</span>
  else if (kind === 'ok') tagNode = <span className={`${styles.tag} ${styles.ok}`}>{tag}</span>
  else
    tagNode = (
      <span className={`${styles.tag} ${styles.neutral}`}>
        <span className={styles.dot} />
        <span>{tag}</span>
      </span>
    )
  return (
    <button
      type="button"
      className={styles.page}
      aria-label={pageLabel(page)}
      aria-current={current ? 'page' : undefined}
      onClick={onGo}
    >
      <span className={styles.number} aria-hidden="true">
        {page.page}
      </span>
      <span aria-hidden="true">{tagNode}</span>
    </button>
  )
}

export interface PageBarProps {
  pages: PageSummary[]
  current: number
  only: boolean
  hasDifferences: boolean
  canStep: boolean
  onGo: (page: number) => void
  onToggleOnly: () => void
  onPrev: () => void
  onNext: () => void
}

export function PageBar(props: PageBarProps) {
  const { pages, current, only, hasDifferences, canStep, onGo, onToggleOnly, onPrev, onNext } = props
  const onePage = pages.length <= 1
  const shown = only ? pages.filter((p) => p.differences > 0) : pages
  if (onePage && !canStep) return null
  return (
    <nav aria-label="Pages" className={styles.bar}>
      <div className={styles.top}>
        {onePage ? (
          <span />
        ) : (
          <h2 className={styles.heading} aria-live="polite">
            Page {current} of {pages.length}
          </h2>
        )}
        <div className={styles.controls}>
          {!onePage && hasDifferences && (
            <button
              type="button"
              className={`${ui.button} ${ui.secondary}`}
              aria-pressed={only}
              onClick={onToggleOnly}
            >
              {only ? 'Show all pages' : 'Only pages with differences'}
            </button>
          )}
          {canStep && (
            <>
              <button type="button" className={`${ui.button} ${ui.secondary}`} onClick={onPrev}>
                Previous difference
              </button>
              <button type="button" className={`${ui.button} ${ui.primary}`} onClick={onNext}>
                Next difference
              </button>
            </>
          )}
        </div>
      </div>
      {!onePage && (
        <ul className={styles.pages}>
          {shown.map((page) => (
            <li key={page.page}>
              <PageButton page={page} current={page.page === current} onGo={() => onGo(page.page)} />
            </li>
          ))}
        </ul>
      )}
    </nav>
  )
}
