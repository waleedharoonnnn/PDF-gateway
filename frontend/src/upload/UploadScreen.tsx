import { useEffect, useRef, useState } from 'react'
import { ApiError, errorText } from '../api/client'
import { isRunning, useLimits, useRecentScans, useScan } from '../api/hooks'
import type { ScanDetail } from '../api/schema'
import { Header, LocalNote } from '../components/Header'
import { megabytes } from '../lib/format'
import { checkFile, submit, type Source } from '../lib/submissions'
import { RecentChecks } from './RecentChecks'
import { TrickCards } from './TrickCards'
import { type LimitReached, UploadPanel } from './UploadPanel'
import styles from './UploadScreen.module.css'

const DAILY_CODES = new Set(['daily_limit', 'daily_limit_account'])

export function UploadScreen() {
  const limits = useLimits()
  const [source, setSource] = useState<Source | null>(null)
  const [sending, setSending] = useState<string | null>(null)
  const [started, setStarted] = useState<ScanDetail | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [limitReached, setLimitReached] = useState<LimitReached | null>(null)
  const { scan, error: pollError, reload } = useScan(started?.id ?? null, started)
  const finishedKey = scan && !isRunning(scan) ? `${scan.id}:${scan.status}` : null
  const recent = useRecentScans(finishedKey)
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    heading.current?.focus()
  }, [])

  const start = async (next: Source, name: string) => {
    setProblem(null)
    setSource(next)
    setStarted(null)
    setSending(name)
    try {
      setStarted(await submit(next))
    } catch (error) {
      setStarted(null)
      if (error instanceof ApiError && DAILY_CODES.has(error.code)) {
        setLimitReached({ message: error.message, mine: error.code === 'daily_limit_account' })
      } else {
        setProblem(errorText(error))
      }
    } finally {
      setSending(null)
    }
  }

  const onFile = (file: File) => {
    const maxText = limits ? megabytes(limits.max_file_mb) : null
    const wrong = checkFile(file, limits?.max_file_bytes ?? null, maxText)
    if (wrong) {
      setProblem(wrong)
      return
    }
    void start({ kind: 'file', file }, file.name)
  }

  const onSample = () => void start({ kind: 'sample' }, 'the sample')

  const reset = () => {
    setStarted(null)
    setSource(null)
    setProblem(null)
  }

  return (
    <div className={styles.screen}>
      <Header>
        <LocalNote />
      </Header>
      <main className={styles.main}>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          See what your AI will actually read
        </h1>
        <div className={styles.panel}>
          <UploadPanel
            limits={limits}
            scan={scan}
            sending={sending}
            problem={problem}
            limitReached={limitReached}
            pollError={pollError}
            onFile={onFile}
            onSample={onSample}
            onRetry={() => {
              if (source) void start(source, source.kind === 'file' ? source.file.name : 'the sample')
            }}
            onReset={reset}
            onReload={reload}
          />
          <TrickCards />
        </div>
        <RecentChecks
          scans={recent.scans}
          failed={recent.error !== null && recent.scans === null}
          onSample={onSample}
          busy={sending !== null || (scan !== null && isRunning(scan))}
        />
      </main>
    </div>
  )
}
