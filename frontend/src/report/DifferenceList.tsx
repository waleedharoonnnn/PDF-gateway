import type { Finding, PageSummary, Verdict } from '../api/schema'
import { capitalize, listPages } from '../lib/format'
import { groupFindings } from '../lib/findings'
import { howLine, matchNote, reviewNotes } from '../lib/summary'
import styles from './DifferenceList.module.css'

export interface DifferenceListProps {
  ordered: Finding[]
  pages: PageSummary[]
  verdict: Verdict
  selectedId: string | null
  onPick: (finding: Finding) => void
}

export function DifferenceList({ ordered, pages, verdict, selectedId, onPick }: DifferenceListProps) {
  const groups = groupFindings(ordered)
  const notes = reviewNotes(pages)
  const match = matchNote(pages)
  return (
    <section className={styles.list} aria-labelledby="differences-heading">
      <h2 id="differences-heading" className={styles.heading}>
        What’s different
      </h2>
      {groups.map((group) => (
        <div key={group.key} className={styles.group}>
          <h3 className={styles.groupName}>{group.name}</h3>
          <ul className={styles.cards}>
            {group.findings.map((finding) => (
              <li key={finding.id}>
                <button
                  type="button"
                  className={styles.card}
                  aria-pressed={finding.id === selectedId}
                  onClick={() => onPick(finding)}
                >
                  <strong className={styles.title}>{finding.title}</strong>
                  <span className={styles.how}>{howLine(finding.explanation)}</span>
                  {finding.pages.length > 1 && (
                    <span className={styles.pages}>{capitalize(listPages(finding.pages))}</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {ordered.length === 0 && (
        <p className={verdict === 'passed' ? styles.match : styles.none}>
          No differences between the page and the file.
        </p>
      )}
      {notes.length > 0 && (
        <ul className={styles.notes}>
          {notes.map((note) => (
            <li key={note}>
              <span className={styles.dot} aria-hidden="true" />
              {note}
            </li>
          ))}
        </ul>
      )}
      {match && verdict !== 'passed' && <p className={styles.match}>{match}</p>}
    </section>
  )
}
