import { useMemo, useRef, useState } from 'react'
import type { Finding, ScanDetail } from '../api/schema'
import { findingsOnPage, orderFindings, pageFor, stepFinding } from '../lib/findings'
import { START_POS } from '../lib/views'
import { DifferenceList } from './DifferenceList'
import { PageBar } from './PageBar'
import styles from './ReportScreen.module.css'
import { SafeTextPanel } from './SafeTextPanel'
import { SliderView } from './SliderView'

function reducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** The finished report of a file that was compared (passed or needs review). */
export function ReportView({ scan }: { scan: ScanDetail }) {
  const ordered = useMemo(() => orderFindings(scan.findings), [scan.findings])
  const pages = useMemo(() => [...scan.pages].sort((a, b) => a.page - b.page), [scan.pages])
  const first = ordered[0] ?? null
  const [page, setPage] = useState(() => (first ? Math.min(...first.pages) : (pages[0]?.page ?? 1)))
  const [selected, setSelected] = useState<string | null>(first?.id ?? null)
  const [pos, setPos] = useState(START_POS)
  const [only, setOnly] = useState(false)
  const documentRef = useRef<HTMLElement>(null)

  const summary = pages.find((p) => p.page === page) ?? pages[0]

  const showDocument = () => {
    const node = documentRef.current
    if (!node || typeof node.scrollIntoView !== 'function') return
    const rect = node.getBoundingClientRect()
    if (rect.top < 0 || rect.top > window.innerHeight * 0.6) {
      node.scrollIntoView({ behavior: reducedMotion() ? 'auto' : 'smooth', block: 'start' })
    }
  }

  const pick = (finding: Finding, reveal = true) => {
    setPage(pageFor(finding, page))
    setSelected(finding.id)
    setPos(START_POS)
    if (reveal) showDocument()
  }

  const goPage = (n: number) => {
    setPage(n)
    setSelected(findingsOnPage(ordered, n)[0]?.id ?? null)
  }

  const step = (direction: 1 | -1) => {
    const next = stepFinding(ordered, selected, page, direction)
    if (next) pick(next, false)
  }

  const toggleOnly = () => {
    const next = !only
    if (next && first && !pages.some((p) => p.page === page && p.differences > 0)) pick(first, false)
    setOnly(next)
  }

  if (!summary) return null

  return (
    <>
      <PageBar
        pages={pages}
        current={page}
        only={only}
        hasDifferences={ordered.length > 0}
        canStep={pages.length > 1 ? ordered.length > 0 : ordered.length > 1}
        onGo={goPage}
        onToggleOnly={toggleOnly}
        onPrev={() => step(-1)}
        onNext={() => step(1)}
      />
      <div className={styles.columns}>
        <section ref={documentRef} className={styles.document} aria-label="Page and file comparison">
          <SliderView
            scanId={scan.id}
            page={summary}
            findings={findingsOnPage(ordered, page)}
            selectedId={selected}
            files={scan.files}
            pos={pos}
            onPos={setPos}
          />
        </section>
        <div className={styles.side}>
          <DifferenceList
            ordered={ordered}
            pages={pages}
            verdict={scan.verdict ?? 'needs_review'}
            selectedId={selected}
            onPick={(finding) => pick(finding)}
          />
        </div>
      </div>
      <SafeTextPanel pages={scan.safe_text} current={page} />
    </>
  )
}
