import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

// Cordis serves a Service through views derived from its prototype, so a
// `#private` member fails its brand check on every call made through a view:
// "Receiver must be an instance of class ...". Plain members are inherited.
test('the service class declares no private brand members', () => {
  const source = readFileSync(new URL('../src/connection.ts', import.meta.url), 'utf8')
  const offenders = source
    .split('\n')
    .map((line, index) => ({ line, number: index + 1 }))
    .filter(({ line }) => /(^|[^`\w])#[A-Za-z_]\w*\s*[(:<]/.test(line) && !line.trimStart().startsWith('//'))
  assert.deepEqual(offenders, [])
})
