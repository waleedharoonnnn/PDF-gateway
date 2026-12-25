import { useEffect, useRef, useState } from 'react'
import { ApiError, errorText } from '../api/client'
import { isRunning, useScan } from '../api/hooks'
import type { ScanDetail } from '../api/schema'
import { CheckingSteps } from '../components/CheckingSteps'
import { CheckAnotherLink, Header } from '../components/Header'
import ui from '../components/ui.module.css'
import { UPLOAD_HREF, navigate, reportHref } from '../lib/route'
import { sourceOf, submit } from '../lib/submissions'
import { reportHeadline } from '../lib/summary'
import styles from './ReportScreen.module.css'
import { ReportView } from './ReportView'

function Title({ title, summary }: { title: string; summary?: string }) {
  const ref = useRef<HTMLHeadingElement>(null)
  // Move focus to the headline when it changes (a new screen or a finished check), so
  // keyboard and screen reader users start at the answer.
  useEffect(() => {
    ref.current?.focus()
  }, [title])
  return (
    <div className={styles.head}>
      <h1 ref={ref} tabIndex={-1} className={styles.title}>
        {title}
      </h1>
      {summary && <p className={styles.summary}>{summary}</p>}
    </div>
  )
}

function Failed({ scan }: { scan: ScanDetail }) {
  const [problem, setProblem] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const retry = async () => {
    const source = sourceOf(scan.id)
    if (!source) {
      navigate(UPLOAD_HREF) // the file is no longer in memory: choose it again
      return
    }
    setSending(true)
    setProblem(null)
    try {
      const next = await submit(source)
      navigate(reportHref(next.id))
    } catch (error) {
      setProblem(errorText(error))
    } finally {
      setSending(false)
    }
  }
  return (
    <div className={styles.box}>
      <p className={styles.problem}>It has no result, so don’t rely on it yet.</p>
      <div className={styles.actions}>
        <button
          type="button"
          className={`${ui.button} ${ui.large} ${ui.primary}`}
          onClick={() => void retry()}
          disabled={sending}
        >
          Try again
        </button>
        <a className={`${ui.button} ${ui.large} ${ui.secondary}`} href={UPLOAD_HREF}>
          Check another file
        </a>
      </div>
      {problem && (
        <p className={styles.problem} role="alert">
          {problem}
        </p>
      )}
    </div>
  )
}

function Body({ id }: { id: string }) {
  const { scan, error, reload } = useScan(id)

  if (!scan) {
    if (error) {
      const missing = error instanceof ApiError && error.status === 404
      return (
        <>
          <Title
            title={missing ? 'We couldn’t find this check' : 'We couldn’t load this report'}
            summary={errorText(error)}
          />
          <div className={styles.actions}>
            {!missing && (
              <button type="button" className={`${ui.button} ${ui.large} ${ui.primary}`} onClick={reload}>
                Try again
              </button>
            )}
            <a className={`${ui.button} ${ui.large} ${ui.secondary}`} href={UPLOAD_HREF}>
              Check another file
            </a>
          </div>
        </>
      )
    }
    return <Title title="Loading the report" />
  }

  const headline = reportHeadline(scan)

  if (isRunning(scan)) {
    return (
      <>
        <Title title={headline.title} summary={headline.summary} />
        <div className={styles.box} aria-live="polite">
          <CheckingSteps scan={scan} />
        </div>
      </>
    )
  }

  if (scan.status === 'failed') {
    return (
      <>
        <Title title={headline.title} summary={headline.summary} />
        <Failed scan={scan} />
      </>
    )
  }

  if (scan.verdict === 'blocked' || scan.pages.length === 0) {
    return (
      <>
        <Title title={headline.title} summary={headline.summary} />
        <div className={styles.actions}>
          <a className={`${ui.button} ${ui.large} ${ui.primary}`} href={UPLOAD_HREF}>
            Check another file
          </a>
        </div>
      </>
    )
  }

  return (
    <>
      <Title title={headline.title} summary={headline.summary} />
      <ReportView key={scan.id} scan={scan} />
    </>
  )
}

export function ReportScreen({ id }: { id: string }) {
  return (
    <div className={styles.screen}>
      <Header>
        <CheckAnotherLink />
      </Header>
      <main className={styles.main}>
        <Body key={id} id={id} />
      </main>
    </div>
  )
}
