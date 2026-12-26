import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { api, errorText, type Me } from '../api/client'
import { Header, LocalNote } from '../components/Header'
import ui from '../components/ui.module.css'
import { UPLOAD_HREF } from '../lib/route'
import styles from './LoginScreen.module.css'

type Mode = 'login' | 'signup'

export interface LoginScreenProps {
  onSignedIn: (me: Me) => void
  /** A guest who chose "Sign up": only the sign-up form, and a way back. */
  guest?: boolean
}

export const MIN_PASSWORD = 8

/** Not drawn in the design: built from the upload panel (paper, 16 px corners, the
 * same buttons and type). No dark panel: ink means "what the file says". */
export function LoginScreen({ onSignedIn, guest = false }: LoginScreenProps) {
  const [mode, setMode] = useState<Mode>(guest ? 'signup' : 'login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [working, setWorking] = useState<'form' | 'guest' | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const emailId = useId()
  const passwordId = useId()
  const hintId = useId()

  useEffect(() => {
    heading.current?.focus()
  }, [])

  const switchTo = (next: Mode) => {
    setMode(next)
    setProblem(null)
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    setProblem(null)
    if (mode === 'signup' && password.length < MIN_PASSWORD) {
      setProblem(`Use a password of at least ${MIN_PASSWORD} characters.`)
      return
    }
    setWorking('form')
    try {
      onSignedIn(mode === 'login' ? await api.logIn(email, password) : await api.signUp(email, password))
    } catch (error) {
      setProblem(errorText(error))
      setWorking(null)
    }
  }

  const asGuest = async () => {
    setProblem(null)
    setWorking('guest')
    try {
      onSignedIn(await api.continueAsGuest())
    } catch (error) {
      setProblem(errorText(error))
      setWorking(null)
    }
  }

  const title = guest ? 'Sign up to keep your checks' : 'See what your AI will actually read'
  return (
    <div className={styles.screen}>
      <Header>
        <LocalNote />
      </Header>
      <main className={styles.main}>
        <h1 ref={heading} tabIndex={-1} className={styles.title}>
          {title}
        </h1>
        <section className={styles.paper} aria-label={mode === 'login' ? 'Log in' : 'Sign up'}>
          {!guest && (
            <div className={styles.modes} role="group" aria-label="Log in or sign up">
              <button
                type="button"
                className={`${ui.button} ${mode === 'login' ? ui.primary : ui.secondary}`}
                aria-pressed={mode === 'login'}
                onClick={() => switchTo('login')}
              >
                Log in
              </button>
              <button
                type="button"
                className={`${ui.button} ${mode === 'signup' ? ui.primary : ui.secondary}`}
                aria-pressed={mode === 'signup'}
                onClick={() => switchTo('signup')}
              >
                Sign up
              </button>
            </div>
          )}

          <form className={styles.form} onSubmit={(event) => void submit(event)} noValidate>
            <h2 className={styles.formHeading}>{mode === 'login' ? 'Log in with your email' : 'Make an account'}</h2>
            <div className={styles.field}>
              <label htmlFor={emailId}>Email</label>
              <input
                id={emailId}
                className={styles.input}
                type="email"
                autoComplete="email"
                required
                maxLength={254}
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>
            <div className={styles.field}>
              <label htmlFor={passwordId}>Password</label>
              <input
                id={passwordId}
                className={styles.input}
                type="password"
                autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                required
                maxLength={128}
                aria-describedby={mode === 'signup' ? hintId : undefined}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
              {mode === 'signup' && (
                <p id={hintId} className={styles.hint}>
                  At least {MIN_PASSWORD} characters. No email is sent to confirm it.
                </p>
              )}
            </div>
            <div className={styles.actions}>
              <button
                type="submit"
                className={`${ui.button} ${ui.large} ${ui.primary}`}
                disabled={working !== null || !email || !password}
              >
                {working === 'form' ? 'One moment…' : mode === 'login' ? 'Log in' : 'Sign up'}
              </button>
              {guest && (
                <a className={`${ui.button} ${ui.large} ${ui.secondary}`} href={UPLOAD_HREF}>
                  Back to checking
                </a>
              )}
            </div>
            <p aria-live="polite" className={problem ? `${styles.hint} ${styles.problem}` : styles.hint}>
              {problem ?? ''}
            </p>
          </form>

          {!guest && (
            <div className={styles.guest}>
              <h2 className={styles.formHeading}>Just trying it?</h2>
              <p className={styles.lead}>
                Continue without an account. Only this browser can see your checks, for 7 days. Sign up later to
                keep them.
              </p>
              <div className={styles.actions}>
                <button
                  type="button"
                  className={`${ui.button} ${ui.large} ${ui.secondary}`}
                  disabled={working !== null}
                  onClick={() => void asGuest()}
                >
                  {working === 'guest' ? 'One moment…' : 'Continue as guest'}
                </button>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  )
}
