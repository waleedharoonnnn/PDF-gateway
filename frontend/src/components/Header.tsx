import type { ReactNode } from 'react'
import styles from './Header.module.css'

export function Header({ children }: { children: ReactNode }) {
  return (
    <header className={styles.header}>
      <strong className={styles.name}>PDF Gateway</strong>
      {children}
    </header>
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
