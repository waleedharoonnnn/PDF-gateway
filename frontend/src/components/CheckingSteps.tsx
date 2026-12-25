import { stepViews, type Progress } from '../lib/views'
import styles from './CheckingSteps.module.css'

export function CheckingSteps({ scan }: { scan: Progress }) {
  return (
    <ol className={styles.steps}>
      {stepViews(scan).map((step) => (
        <li key={step.label} className={step.started ? `${styles.step} ${styles.started}` : styles.step}>
          <span>{step.label}</span>
          <strong className={styles.status}>{step.status}</strong>
        </li>
      ))}
    </ol>
  )
}
