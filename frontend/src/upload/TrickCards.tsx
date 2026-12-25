import { useState } from 'react'
import { TRICKS } from '../lib/views'
import styles from './TrickCards.module.css'

export function TrickCards() {
  // One card starts open, as in the design, to show what pressing does.
  const [open, setOpen] = useState<Record<string, boolean>>({ label: true })
  return (
    <section className={styles.panel} aria-labelledby="tricks-heading">
      <div>
        <h2 id="tricks-heading" className={styles.heading}>
          Four tricks it catches
        </h2>
        <p className={styles.hint}>Press one to look underneath.</p>
      </div>
      <ul className={styles.grid}>
        {TRICKS.map((trick) => {
          const isOpen = Boolean(open[trick.id])
          return (
            <li key={trick.id}>
              <button
                type="button"
                className={styles.card}
                aria-pressed={isOpen}
                onClick={() => setOpen((prev) => ({ ...prev, [trick.id]: !isOpen }))}
              >
                <span className={styles.name}>{trick.name}</span>
                <span className={styles.word}>{isOpen ? trick.file : trick.page}</span>
                <span className={styles.side}>{isOpen ? 'What the file says' : 'What you see'}</span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
