import { useRef, useState, type CSSProperties, type MouseEvent } from 'react'
import { api, errorText, type Me } from '../api/client'
import { SignInDialog } from './SignInDialog'
import styles from './StartScreen.module.css'

export interface StartScreenProps {
  onSignedIn: (me: Me) => void
}

const LIFT_START = 78
const LIFT_MAX = 92

/** The four tricks, as the landing page shows them: what the page shows, then what the file says. */
const TRICKS = [
  { page: 'APPROVED', file: 'DECLINED', how: 'The font draws one letter and stores another.' },
  { page: 'UNTIED', file: 'UNITED', how: 'The letters are stored in a different order.' },
  { page: '100.00 USD', file: '900.00 USD', how: 'A hidden label gives software another amount.' },
  { page: 'REJECT', file: 'changed to ACCEPT', how: 'Extra words are there, but invisible.' },
] as const

/** The start screen from design/pdf-gateway-landing.html. An invoice whose corner lifts to
 * show what the file says underneath, the four tricks, and the three verdicts.
 * "Continue with email" opens the sign-in pop-up; "Continue as guest" goes straight to
 * checking. */
export function StartScreen({ onSignedIn }: StartScreenProps) {
  const how = useRef<HTMLElement>(null)
  const [lift, setLift] = useState(LIFT_START)
  const [open, setOpen] = useState(false)
  const [working, setWorking] = useState(false)
  const [problem, setProblem] = useState('')

  const asGuest = async () => {
    setProblem('')
    setWorking(true)
    try {
      onSignedIn(await api.continueAsGuest())
    } catch (error) {
      setProblem(errorText(error))
      setWorking(false)
    }
  }

  // The app keeps its screens in the URL hash, so "#how" is not followed: scroll there instead.
  const toHow = (event: MouseEvent<HTMLAnchorElement>) => {
    event.preventDefault()
    const reduce =
      typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    how.current?.scrollIntoView?.({ behavior: reduce ? 'auto' : 'smooth' })
    how.current?.focus({ preventScroll: true })
  }

  // The pop-up sits outside the landing's font, so it looks the same wherever it opens.
  return (
    <>
      <div inert={open} className={styles.screen}>
        <section className={styles.hero}>
          <header className={styles.header}>
            <div className={styles.name}>PDF Gateway</div>
            <a href="#how" className={styles.howLink} onClick={toHow}>
              How it works
            </a>
          </header>
          <div className={styles.heroRow}>
            <div className={styles.heroText}>
              <h1 className={styles.title}>Do you trust your PDFs?</h1>
              <p className={styles.lead}>There may be something in them you never see. Your AI reads it anyway.</p>
              <div className={styles.actions}>
                <button type="button" className={`${styles.button} ${styles.primary}`} onClick={() => setOpen(true)}>
                  Continue with email
                </button>
                <button
                  type="button"
                  className={`${styles.button} ${styles.secondary}`}
                  disabled={working}
                  onClick={() => void asGuest()}
                >
                  {working ? 'One moment…' : 'Continue as guest'}
                </button>
              </div>
              <p aria-live="polite" className={styles.problem}>
                {problem}
              </p>
            </div>

            <div className={styles.sheetColumn}>
              <div className={styles.sheet} style={{ '--lift': lift } as CSSProperties}>
                <div className={styles.fileSide}>
                  <div className={styles.corner}>
                    <div className={styles.fileLabel}>The file says</div>
                    <div className={styles.amount}>
                      <span className={styles.mark}>900.00 USD</span>
                    </div>
                  </div>
                </div>
                <div className={styles.pageSide}>
                  <div className={styles.invoice}>
                    <div className={styles.invoiceTitle}>Invoice</div>
                    <div className={styles.total}>100.00 USD</div>
                    <div className={`${styles.item} ${styles.itemFirst}`}>
                      <span>Website copy</span>
                      <span>70.00</span>
                    </div>
                    <div className={styles.item}>
                      <span>Proofreading</span>
                      <span>30.00</span>
                    </div>
                  </div>
                  <div className={styles.corner}>
                    <div className={styles.pageLabel}>Please pay</div>
                    <div className={styles.amount}>100.00 USD</div>
                  </div>
                </div>
                <div aria-hidden="true" className={styles.fold} />
              </div>
              <label htmlFor="lift" className={styles.liftLabel}>
                Lift the page
              </label>
              <input
                id="lift"
                type="range"
                className={styles.lift}
                min={0}
                max={LIFT_MAX}
                value={lift}
                onChange={(event) => setLift(Number(event.target.value))}
              />
            </div>
          </div>
        </section>

        <section className={styles.tricks}>
          <p className={styles.statement}>
            A PDF keeps a picture for you and text for software.{' '}
            <span className={styles.highlight}>They are supposed to match.</span> PDF Gateway tells you when they
            don’t.
          </p>
          <div className={styles.trickGrid}>
            {TRICKS.map((trick) => (
              <div key={trick.page}>
                <div className={styles.pair}>
                  <div className={styles.pairPage}>
                    <span className={styles.pairLabel}>Page</span>
                    {trick.page}
                  </div>
                  <div className={styles.pairFile}>
                    <span className={`${styles.pairLabel} ${styles.pairFileLabel}`}>File</span>
                    <span className={styles.pairMark}>{trick.file}</span>
                  </div>
                </div>
                <p className={styles.trickHow}>{trick.how}</p>
              </div>
            ))}
          </div>
          <p className={styles.testLine}>
            In our own test, ChatGPT and Claude were fooled by all four of these. Grok was fooled by one.
          </p>
        </section>

        <section id="how" ref={how} tabIndex={-1} className={styles.how}>
          <div className={styles.howRow}>
            <div className={styles.howText}>
              <h2 className={styles.howTitle}>Check it before your AI reads it</h2>
              <p className={styles.howLead}>
                Add a PDF. We look at the page like a person, read the file like a program, and show you every
                difference. You also get safe text, taken only from what is visible.
              </p>
            </div>
            <div className={styles.verdicts}>
              <div className={styles.verdict}>
                <h3 className={styles.verdictName}>Passed</h3>
                <p className={styles.verdictText}>The page and the file match.</p>
              </div>
              <div className={styles.verdict}>
                <h3 className={styles.verdictName}>Needs review</h3>
                <p className={styles.verdictText}>Something differs, or a part was hard to read. Have a look.</p>
              </div>
              <div className={styles.verdict}>
                <h3 className={styles.verdictName}>Blocked</h3>
                <p className={styles.verdictText}>The file couldn’t be opened safely.</p>
              </div>
            </div>
          </div>
        </section>

        <footer className={styles.footer}>
          <span>PDF Gateway</span>
          <span>Files are deleted after 24 hours, reports after 30 days.</span>
        </footer>
      </div>
      {open && <SignInDialog initialMode="signin" onSignedIn={onSignedIn} onClose={() => setOpen(false)} />}
    </>
  )
}
