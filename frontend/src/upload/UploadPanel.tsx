import { useContext, useEffect, useId, useRef, useState, type DragEvent } from 'react'
import { errorText } from '../api/client'
import { isRunning } from '../api/hooks'
import type { Limits, ScanDetail } from '../api/schema'
import { CheckingSteps } from '../components/CheckingSteps'
import { AccountContext } from '../components/account'
import ui from '../components/ui.module.css'
import { plural } from '../lib/format'
import { reportHref, SIGNUP_HREF } from '../lib/route'
import { NOT_TRUE_NOTE, checkingTitle, reportHeadline } from '../lib/summary'
import { finishedTitle, limitsHint, startingProgress } from '../lib/views'
import styles from './UploadScreen.module.css'

function DocumentIcon() {
  return (
    <svg width="52" height="60" viewBox="0 0 52 60" aria-hidden="true">
      <path d="M2 2h32l16 16v40H2z" fill="#FFFFFF" stroke="#181622" strokeWidth="2.5" />
      <path d="M26 2h8l16 16v40H26z" fill="#181622" />
      <path d="M10 26h12M10 35h12M10 44h12" stroke="#181622" strokeWidth="2.5" />
      <path d="M31 26h12M31 35h12" stroke="#FFF3DC" strokeWidth="2.5" />
      <path d="M31 44h12" stroke="#FF8A70" strokeWidth="3.5" />
    </svg>
  )
}

function Finished({ scan, onRetry, onReset }: { scan: ScanDetail; onRetry: () => void; onReset: () => void }) {
  const another = (
    <button type="button" className={`${ui.button} ${ui.large} ${ui.secondary}`} onClick={onReset}>
      Check another file
    </button>
  )
  if (scan.status === 'failed') {
    return (
      <>
        <p className={styles.busyText}>It has no result, so don’t rely on it yet.</p>
        <div className={styles.actions}>
          <button type="button" className={`${ui.button} ${ui.large} ${ui.primary}`} onClick={onRetry}>
            Try again
          </button>
          {another}
        </div>
      </>
    )
  }
  const differences = scan.differences ?? 0
  const link =
    scan.verdict === 'needs_review' && differences > 0 ? (
      <a className={`${ui.button} ${ui.large} ${ui.toDifferences}`} href={reportHref(scan.id)}>
        See the {plural(differences, 'difference')}
      </a>
    ) : (
      <a className={`${ui.button} ${ui.large} ${ui.primary}`} href={reportHref(scan.id)}>
        See the report
      </a>
    )
  let text: string | null = null
  if (scan.verdict === 'passed') text = NOT_TRUE_NOTE
  else if (scan.verdict === 'blocked') text = reportHeadline(scan).summary
  return (
    <>
      {text && <p className={styles.busyText}>{text}</p>}
      <div className={styles.actions}>
        {link}
        {another}
      </div>
    </>
  )
}

/** A daily limit was reached (batch 7): the site's, or this account's own. */
export interface LimitReached {
  message: string
  mine: boolean
}

function TryTomorrow({ limit }: { limit: LimitReached }) {
  const account = useContext(AccountContext)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  return (
    <div className={styles.idle} aria-live="polite">
      <DocumentIcon />
      <h2 ref={heading} tabIndex={-1} className={styles.dropHeading}>
        Try again tomorrow
      </h2>
      <p className={styles.lead}>{limit.message}</p>
      {limit.mine && account?.me.kind === 'guest' ? (
        <div className={styles.actions}>
          <a className={`${ui.button} ${ui.large} ${ui.primary}`} href={SIGNUP_HREF}>
            Sign up for more checks each day
          </a>
        </div>
      ) : null}
      <p className={styles.hint}>Checks you already made are still below.</p>
    </div>
  )
}

export interface UploadPanelProps {
  limits: Limits | null
  /** The check in progress or just finished, or null when idle. */
  scan: ScanDetail | null
  /** The file name while the upload is on its way and there is no scan yet. */
  sending: string | null
  problem: string | null
  limitReached?: LimitReached | null
  pollError: unknown
  onFile: (file: File) => void
  onSample: () => void
  onRetry: () => void
  onReset: () => void
  onReload: () => void
}

export function UploadPanel(props: UploadPanelProps) {
  const { limits, scan, sending, problem, pollError, onFile, onSample, onRetry, onReset, onReload } = props
  const limitReached = props.limitReached ?? null
  const inputId = useId()
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0)
  const busy = sending !== null || scan !== null

  const onDragEnter = (event: DragEvent) => {
    if (busy || !event.dataTransfer.types.includes('Files')) return
    event.preventDefault()
    depth.current += 1
    setDragging(true)
  }
  const onDragLeave = () => {
    depth.current = Math.max(0, depth.current - 1)
    if (depth.current === 0) setDragging(false)
  }
  const onDrop = (event: DragEvent) => {
    event.preventDefault()
    depth.current = 0
    setDragging(false)
    if (busy) return
    const file = event.dataTransfer.files[0]
    if (file) onFile(file)
  }

  let body
  if (!busy && limitReached) {
    body = <TryTomorrow limit={limitReached} />
  } else if (!busy) {
    body = (
      <div className={styles.idle}>
        <DocumentIcon />
        <h2 className={styles.dropHeading}>Drop a PDF here</h2>
        <p className={styles.lead}>
          We compare the page you see with the text hidden inside the file, then show you every difference.
        </p>
        <div className={styles.actions}>
          <input
            id={inputId}
            className="visually-hidden"
            type="file"
            accept="application/pdf,.pdf"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = '' // choosing the same file again still starts a check
              if (file) onFile(file)
            }}
          />
          <label htmlFor={inputId} className={`${ui.button} ${ui.large} ${ui.primary}`}>
            Choose a PDF
          </label>
          <button type="button" className={`${ui.button} ${ui.large} ${ui.secondary}`} onClick={onSample}>
            Try a sample
          </button>
        </div>
        <p aria-live="polite" className={problem ? `${styles.hint} ${styles.problem}` : styles.hint}>
          {problem ?? limitsHint(limits)}
        </p>
      </div>
    )
  } else {
    const finished = scan !== null && !isRunning(scan)
    const name = scan?.file_name ?? sending ?? ''
    body = (
      <div className={styles.busy} aria-live="polite">
        <h2 className={styles.busyTitle}>{finished && scan ? finishedTitle(scan) : checkingTitle(name)}</h2>
        <CheckingSteps scan={scan ?? startingProgress()} />
        {pollError ? (
          <>
            <p className={`${styles.hint} ${styles.problem}`}>{errorText(pollError)}</p>
            <div className={styles.actions}>
              <button type="button" className={`${ui.button} ${ui.large} ${ui.primary}`} onClick={onReload}>
                Try again
              </button>
            </div>
          </>
        ) : null}
        {finished && scan ? <Finished scan={scan} onRetry={onRetry} onReset={onReset} /> : null}
      </div>
    )
  }

  return (
    <section
      className={dragging ? `${styles.paper} ${styles.dragging}` : styles.paper}
      aria-label="Check a PDF"
      onDragEnter={onDragEnter}
      onDragOver={(event) => {
        if (!busy) event.preventDefault()
      }}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      {body}
    </section>
  )
}
