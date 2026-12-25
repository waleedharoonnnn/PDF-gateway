import type { BBox, Finding } from '../api/schema'

// Differences in reading order: by first page, then in the order the scanner gave them.
export function orderFindings(findings: readonly Finding[]): Finding[] {
  return findings
    .map((finding, index) => ({ finding, index, first: Math.min(...finding.pages) }))
    .sort((a, b) => a.first - b.first || a.index - b.index)
    .map((entry) => entry.finding)
}

export interface FindingGroup {
  key: string
  name: string // "Page 4" or "Found on 30 pages"
  findings: Finding[]
}

/** Grouped by page. A difference repeated on several pages is one card in its own group,
 * "Found on N pages", placed at its first page (design.md section 8). */
export function groupFindings(ordered: readonly Finding[]): FindingGroup[] {
  const groups: FindingGroup[] = []
  for (const finding of ordered) {
    if (finding.pages.length > 1) {
      groups.push({
        key: 'repeat-' + finding.id,
        name: `Found on ${finding.pages.length} pages`,
        findings: [finding],
      })
      continue
    }
    const page = finding.pages[0]
    const last = groups[groups.length - 1]
    if (last && last.key === 'page-' + page) last.findings.push(finding)
    else groups.push({ key: 'page-' + page, name: `Page ${page}`, findings: [finding] })
  }
  return groups
}

export function findingsOnPage(ordered: readonly Finding[], page: number): Finding[] {
  return ordered.filter((f) => f.pages.includes(page))
}

/** The page to open for a difference: the current one if it is there, else its first. */
export function pageFor(finding: Finding, currentPage: number): number {
  return finding.pages.includes(currentPage) ? currentPage : Math.min(...finding.pages)
}

/**
 * Previous (-1) or Next (+1) difference, wrapping around. With nothing selected, the
 * nearest difference after (or before) the current page.
 */
export function stepFinding(
  ordered: readonly Finding[],
  selectedId: string | null,
  currentPage: number,
  direction: 1 | -1,
): Finding | null {
  if (ordered.length === 0) return null
  const index = ordered.findIndex((f) => f.id === selectedId)
  if (index >= 0) return ordered[(index + direction + ordered.length) % ordered.length]
  const first = (f: Finding) => Math.min(...f.pages)
  const found =
    direction > 0
      ? ordered.find((f) => first(f) > currentPage || f.pages.includes(currentPage))
      : [...ordered].reverse().find((f) => first(f) < currentPage || f.pages.includes(currentPage))
  return found ?? (direction > 0 ? ordered[0] : ordered[ordered.length - 1])
}

/** The boxes of a difference on one page (a difference may have no box on a page). */
export function boxesOn(finding: Finding, page: number): BBox[] {
  return finding.boxes.filter((b) => b.page === page && b.box !== null).map((b) => b.box as BBox)
}
