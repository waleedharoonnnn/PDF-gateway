import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { generate } from './apiTypes.ts'

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8')

describe('generated API types', () => {
  it('src/api/schema.ts matches src/api/openapi.json (run `npm run api:types`)', () => {
    expect(generate(JSON.parse(read('../src/api/openapi.json')))).toBe(read('../src/api/schema.ts'))
  })

  it('types nullable fields, enums, arrays and maps', () => {
    const out = generate({
      components: {
        schemas: {
          Color: { type: 'string', enum: ['red', 'green'] },
          Thing: {
            type: 'object',
            properties: {
              color: { $ref: '#/components/schemas/Color' },
              maybe: { anyOf: [{ type: 'integer' }, { type: 'null' }] },
              list: { type: 'array', items: { anyOf: [{ type: 'string' }, { type: 'null' }] } },
              map: { type: 'object', additionalProperties: { type: 'boolean' } },
            },
          },
        },
      },
    })
    expect(out).toContain('export type Color = "red" | "green"')
    expect(out).toContain('  color: Color')
    expect(out).toContain('  maybe: number | null')
    expect(out).toContain('  list: (string | null)[]')
    expect(out).toContain('    [key: string]: boolean')
  })

  it('fails loudly on a construct it does not know', () => {
    expect(() => generate({ components: { schemas: { X: { type: 'tuple' } } } })).toThrow(/Unsupported/)
  })
})
