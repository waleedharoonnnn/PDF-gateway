import { useEffect, useRef, useState } from 'react'
import type { SafeTextPage } from '../api/schema'
import ui from '../components/ui.module.css'
import { copyText, parseSafeText } from '../lib/safeText'
import styles from './SafeTextPanel.module.css'

function SafeText({ text }: { text: string }) {
  // Plain text only: React escapes every string, nothing is parsed as HTML.
  return (
    <>
      {parseSafeText(text).map((segment, i) => {
        if (segment.kind === 'text') return <span key={i}>{segment.text}</span>
        if (segment.kind === 'hard_to_see') {
          return (
            <span key={i} className={styles.mark} data-mark="hard_to_see">
              <span className={styles.markLabel}>hard to see:</span> {segment.text}
            </span>
          )
        }
        return (
          <span key={i} className={styles.mark} data-mark="uncertain">
            <span className={styles.markLabel}>uncertain:</span> {segment.first}{' '}
            <span className={styles.or}>or</span> {segment.second}
          </span>
        )
      })}
    </>
  )
}

type CopyState = 'idle' | 'copied' | 'failed'

export function SafeTextPanel({ pages, current }: { pages: SafeTextPage[]; current: number }) {
  const [copy, setCopy] = useState<CopyState>('idle')
  const textRef = useRef<HTMLDivElement>(null)
  const page = pages.find((p) => p.page === current) ?? null
  const many = pages.length > 1

  useEffect(() => {
    if (copy !== 'copied') return
    const timer = window.setTimeout(() => setCopy('idle'), 4000)
    return () => window.clearTimeout(timer)
  }, [copy])

  const onCopy = async () => {
    try {
      if (!navigator.clipboard) throw new Error('no clipboard')
      await navigator.clipboard.writeText(copyText(pages))
      setCopy('copied')
    } catch {
      setCopy('failed')
      const node = textRef.current
      const selection = window.getSelection()
      if (node && selection) {
        const range = document.createRange()
        range.selectNodeContents(node)
        selection.removeAllRanges()
        selection.addRange(range)
      }
    }
  }

  const label =
    copy === 'copied'
      ? 'Copied'
      : copy === 'failed'
        ? 'Select the text to copy'
        : many
          ? `Copy all ${pages.length} pages`
          : 'Copy the text'

  return (
    <section className={styles.panel} aria-labelledby="safe-heading">
      <div className={styles.intro}>
        <h2 id="safe-heading" className={styles.heading}>
          Send this text instead
        </h2>
        <p className={styles.lead}>
          Taken only from the visible pages. Read it first: we can’t tell if what’s printed is true.
        </p>
      </div>
      <div className={styles.text} ref={textRef} tabIndex={0} aria-label={`Text of page ${current}`}>
        {`Page ${current}\n`}
        {page && !page.cross_checked && (
          <>
            <span className={styles.unchecked}>
              <span className={styles.dot} aria-hidden="true" />
              Not cross-checked
            </span>
            {'\n'}
          </>
        )}
        {page && page.text.trim() ? (
          <SafeText text={page.text} />
        ) : (
          <span className={styles.empty}>No words were read on this page.</span>
        )}
      </div>
      <button
        type="button"
        className={`${ui.button} ${ui.large} ${ui.primary} ${styles.copy}`}
        aria-live="polite"
        onClick={() => void onCopy()}
        disabled={pages.length === 0}
      >
        {label}
      </button>
    </section>
  )
}
