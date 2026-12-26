// Every package shipped in the built app has a permissive license (CLAUDE.md rule 4,
// batch 7). Walks the runtime dependencies in node_modules; dev tools are not shipped.
import { existsSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

const PERMISSIVE = ['MIT', 'ISC', 'BSD-2-Clause', 'BSD-3-Clause', 'Apache-2.0', '0BSD', 'OFL-1.1']

interface Manifest {
  name: string
  license?: string
  dependencies?: Record<string, string>
}

function manifest(name: string): Manifest {
  const path = join(process.cwd(), 'node_modules', name, 'package.json') // tests run in frontend/
  if (!existsSync(path)) throw new Error(`${name} is not installed: run npm ci`)
  return JSON.parse(readFileSync(path, 'utf8')) as Manifest
}

function runtimePackages(): Manifest[] {
  const root = JSON.parse(readFileSync(join(process.cwd(), 'package.json'), 'utf8')) as Manifest
  const seen = new Map<string, Manifest>()
  const queue = Object.keys(root.dependencies ?? {})
  while (queue.length) {
    const name = queue.shift()!
    if (seen.has(name)) continue
    const m = manifest(name)
    seen.set(name, m)
    queue.push(...Object.keys(m.dependencies ?? {}))
  }
  return [...seen.values()]
}

describe('licenses of the shipped packages', () => {
  const packages = runtimePackages()

  it('finds the runtime packages', () => {
    expect(packages.map((p) => p.name)).toContain('react')
  })

  it.each(packages.map((p) => [p.name, p.license ?? '(none)']))('%s is %s', (_name, license) => {
    const parts = license.replace(/[()]/g, '').split(/\s+OR\s+/)
    expect(parts.some((part) => PERMISSIVE.includes(part.trim()))).toBe(true)
  })
})
