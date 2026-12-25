// Writes src/api/schema.ts from src/api/openapi.json (run by `npm run api:types`).
import { readFileSync, writeFileSync } from 'node:fs'
import { generate } from './apiTypes.ts'

const source = new URL('../src/api/openapi.json', import.meta.url)
const target = new URL('../src/api/schema.ts', import.meta.url)

writeFileSync(target, generate(JSON.parse(readFileSync(source, 'utf8'))), 'utf8')
console.log('Wrote src/api/schema.ts')
