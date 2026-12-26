import type { ScanListItem } from '../api/schema'
import { reportHref } from '../lib/route'
import { resultOf } from '../lib/views'
import styles from './RecentChecks.module.css'

export function RecentChecks({ scans, failed }: { scans: ScanListItem[] | null; failed: boolean }) {
  if (scans === null && !failed) return null // still loading: show nothing rather than jump
  if (failed) {
    return (
      <section aria-labelledby="recent-heading">
        <h2 id="recent-heading" className={styles.heading}>
          Checked earlier
        </h2>
        <p className={styles.emptyText}>We couldn’t load the earlier checks.</p>
      </section>
    )
  }
  if (!scans || scans.length === 0) {
    return (
      <section aria-labelledby="recent-heading" className={styles.empty}>
        <h2 id="recent-heading" className={styles.heading}>
          Nothing checked yet
        </h2>
        <p className={styles.emptyText}>Your checks will appear here.</p>
      </section>
    )
  }
  return (
    <section aria-labelledby="recent-heading">
      <h2 id="recent-heading" className={styles.heading}>
        Checked earlier
      </h2>
      <ul className={styles.list}>
        {scans.map((scan) => {
          const result = resultOf(scan)
          return (
            <li key={scan.id} className={styles.item}>
              <a className={styles.name} href={reportHref(scan.id)}>
                {scan.file_name}
              </a>
              <strong className={`${styles.result} ${styles[result.tone]}`}>{result.text}</strong>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
