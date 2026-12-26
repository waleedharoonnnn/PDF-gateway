import { useContext, type ReactNode } from 'react'
import { SIGNUP_HREF } from '../lib/route'
import { type Account, AccountContext } from './account'
import styles from './Header.module.css'

export function Header({ children }: { children: ReactNode }) {
  const account = useContext(AccountContext)
  return (
    <header className={styles.header}>
      <strong className={styles.name}>PDF Gateway</strong>
      <div className={styles.end}>
        {children}
        {account && <AccountLinks account={account} />}
      </div>
    </header>
  )
}

function AccountLinks({ account }: { account: Account }) {
  const { me, logOut } = account
  if (me.kind === 'guest') {
    return (
      <span className={styles.account}>
        <span className={styles.note}>Guest</span>
        <a className={styles.link} href={SIGNUP_HREF}>
          Sign up
        </a>
        <button type="button" className={styles.textButton} onClick={logOut}>
          Leave
        </button>
      </span>
    )
  }
  return (
    <span className={styles.account}>
      <span className={styles.email}>{me.email}</span>
      <button type="button" className={styles.textButton} onClick={logOut}>
        Log out
      </button>
    </span>
  )
}

export function LocalNote() {
  // True while the app runs on this computer. Batch 8 changes it for the hosted site
  // (design.md section 6).
  return <span className={styles.note}>Files stay on this computer</span>
}

export function CheckAnotherLink() {
  return (
    <a className={styles.link} href="#/">
      Check another file
    </a>
  )
}
