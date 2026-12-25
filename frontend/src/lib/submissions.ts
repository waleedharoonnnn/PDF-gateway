import { api } from '../api/client'
import type { ScanDetail } from '../api/schema'

// What each check in this tab was started from, so "Try again" can send it again. The
// file stays in memory only: after a reload it is gone and "Try again" goes back to the
// upload screen.
export type Source = { kind: 'file'; file: File } | { kind: 'sample' }

const sources = new Map<string, Source>()
const MAX_SOURCES = 10

export async function submit(source: Source): Promise<ScanDetail> {
  const scan = source.kind === 'file' ? await api.createScan(source.file) : await api.createSampleScan()
  if (sources.size >= MAX_SOURCES) {
    const oldest = sources.keys().next().value
    if (oldest !== undefined) sources.delete(oldest)
  }
  sources.set(scan.id, source)
  return scan
}

export function sourceOf(scanId: string): Source | null {
  return sources.get(scanId) ?? null
}

export function forgetSources(): void {
  sources.clear()
}

/** Checked in the browser before uploading; the server checks again. Fixed wording. */
export function checkFile(file: File, maxBytes: number | null, maxText: string | null): string | null {
  const isPdf = file.type === 'application/pdf' || /\.pdf$/i.test(file.name)
  if (!isPdf) return 'This isn’t a PDF. Choose a file that ends in .pdf.'
  if (file.size === 0) return 'This file is empty.'
  if (maxBytes !== null && file.size > maxBytes) return `This file is larger than ${maxText ?? 'the limit'}.`
  return null
}
