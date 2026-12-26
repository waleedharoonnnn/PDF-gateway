import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { api, errorText, type Me } from '../api/client'
import { MAX_PASSWORD, passwordRules, signInProblem, signUpProblem } from '../lib/passwords'
import styles from './SignInDialog.module.css'

export type DialogMode = 'signin' | 'signup'

export interface SignInDialogProps {
  initialMode: DialogMode
  onSignedIn: (me: Me) => void
  onClose: () => void
}

const FOCUSABLE = 'button:not([disabled]), input:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'

/** The sign-in pop-up (first drawn in the lens start screen), with a sign-up mode added (email,
 * password, confirm password and the rules checklist). Closes with ×, Esc or a click
 * outside; the keyboard stays inside while it is open, and focus goes back afterwards. */
export function SignInDialog({ initialMode, onSignedIn, onClose }: SignInDialogProps) {
  const [mode, setMode] = useState<DialogMode>(initialMode)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [shown, setShown] = useState(false)
  const [message, setMessage] = useState('')
  const [working, setWorking] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const emailInput = useRef<HTMLInputElement>(null)
  const titleId = useId()
  const emailId = useId()
  const passId = useId()
  const confirmId = useId()
  const msgId = useId()
  const rulesId = useId()
  const signup = mode === 'signup'

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    emailInput.current?.focus({ preventScroll: true })
    return () => opener?.focus({ preventScroll: true })
  }, [])

  const clear = () => {
    if (message) setMessage('')
  }

  const switchTo = (next: DialogMode) => {
    setMode(next)
    setMessage('')
    setConfirm('')
    emailInput.current?.focus()
  }

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const problem = signup ? signUpProblem(email, password, confirm) : signInProblem(email, password)
    if (problem) {
      setMessage(problem)
      return
    }
    setWorking(true)
    try {
      onSignedIn(signup ? await api.signUp(email.trim(), password) : await api.logIn(email.trim(), password))
    } catch (error) {
      setMessage(errorText(error))
      setWorking(false)
    }
  }

  const keys = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.stopPropagation()
      onClose()
      return
    }
    if (event.key !== 'Tab' || !box.current) return
    const items = [...box.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
    if (items.length === 0) return
    const first = items[0]
    const last = items[items.length - 1]
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  const rules = passwordRules(password, email)
  const title = signup ? 'Sign up' : 'Sign in'

  return (
    <div className={styles.layer} onKeyDown={keys}>
      <button type="button" tabIndex={-1} aria-label="Close sign in" className={styles.backdrop} onClick={onClose} />
      <div ref={box} role="dialog" aria-modal="true" aria-labelledby={titleId} className={styles.dialog}>
        <div className={styles.top}>
          <h2 id={titleId} className={styles.title}>
            {title}
          </h2>
          <button type="button" aria-label="Close" className={styles.close} onClick={onClose}>
            <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
              <path d="M3 3l14 14M17 3L3 17" stroke="currentColor" strokeWidth="2.5" />
            </svg>
          </button>
        </div>
        <form className={styles.form} onSubmit={(event) => void submit(event)} noValidate>
          <div>
            <label htmlFor={emailId} className={styles.label}>
              Email
            </label>
            <input
              id={emailId}
              ref={emailInput}
              className={styles.input}
              type="email"
              autoComplete={signup ? 'email' : 'username'}
              maxLength={254}
              aria-describedby={msgId}
              value={email}
              onChange={(event) => {
                setEmail(event.target.value)
                clear()
              }}
            />
          </div>
          <div>
            <div className={styles.labelRow}>
              <label htmlFor={passId} className={styles.label}>
                Password
              </label>
              <button type="button" className={styles.toggle} aria-pressed={shown} onClick={() => setShown(!shown)}>
                {shown ? 'Hide' : 'Show'}
              </button>
            </div>
            <input
              id={passId}
              className={styles.input}
              type={shown ? 'text' : 'password'}
              autoComplete={signup ? 'new-password' : 'current-password'}
              maxLength={MAX_PASSWORD}
              aria-describedby={signup ? `${rulesId} ${msgId}` : msgId}
              value={password}
              onChange={(event) => {
                setPassword(event.target.value)
                clear()
              }}
            />
            {signup && (
              <ul id={rulesId} className={styles.rules} aria-label="Password rules">
                {rules.map((rule) => (
                  <li key={rule.id} className={rule.met ? styles.met : styles.unmet}>
                    <span aria-hidden="true" className={styles.mark}>
                      {rule.met ? '✓' : '○'}
                    </span>
                    {rule.label}
                    <span className="visually-hidden">{rule.met ? ', done' : ', not yet'}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {signup && (
            <div>
              <label htmlFor={confirmId} className={styles.label}>
                Confirm password
              </label>
              <input
                id={confirmId}
                className={styles.input}
                type={shown ? 'text' : 'password'}
                autoComplete="new-password"
                maxLength={MAX_PASSWORD}
                aria-describedby={msgId}
                value={confirm}
                onChange={(event) => {
                  setConfirm(event.target.value)
                  clear()
                }}
              />
              {confirm !== '' && (
                <p className={confirm === password ? `${styles.matchLine} ${styles.met}` : `${styles.matchLine} ${styles.unmet}`}>
                  <span aria-hidden="true" className={styles.mark}>
                    {confirm === password ? '✓' : '○'}
                  </span>
                  {confirm === password ? 'Passwords match' : 'Passwords do not match yet'}
                </p>
              )}
            </div>
          )}
          <p id={msgId} aria-live="polite" className={styles.message}>
            {message}
          </p>
          <button type="submit" className={styles.submit} disabled={working}>
            {working ? 'One moment…' : title}
          </button>
        </form>
        <p className={styles.footer}>
          {signup ? 'Have an account? ' : 'New here? '}
          <button type="button" className={styles.switch} onClick={() => switchTo(signup ? 'signin' : 'signup')}>
            {signup ? 'Sign in' : 'Sign up'}
          </button>
        </p>
      </div>
    </div>
  )
}
