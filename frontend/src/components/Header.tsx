import { useContext, type ReactNode } from 'react'
import { filesNote } from '../lib/format'
import { SIGNUP_HREF } from '../lib/route'
import { type Account, AccountContext } from './account'
import styles from './Header.module.css'

export function Header({ children }: { children: ReactNode }) {
  const account = useContext(AccountContext)
  return (
    <header className={styles.header}>
      {account ? (
        // Signed in or a guest: the name goes back to the upload screen.
        <a className={`${styles.name} ${styles.home}`} href="#/">
          PDF Gateway
        </a>
      ) : (
        <strong className={styles.name}>PDF Gateway</strong>
      )}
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

/** What happens to the file (design.md section 6), with the hours from GET /limits. */
export function FilesNote({ retentionHours }: { retentionHours: number | null }) {
  return <span className={styles.note}>{filesNote(retentionHours)}</span>
}

export function CheckAnotherLink() {
  return (
    <a className={styles.link} href="#/">
      Check another file
    </a>
  )
}
