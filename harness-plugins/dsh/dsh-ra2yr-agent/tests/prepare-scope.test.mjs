import assert from 'node:assert/strict'
import { test } from 'node:test'

import { prepareScope } from '../lib/prepare-scope.js'

const base = { spawn: 'spawn-a', map: 'map-a', display: 'display-a', runtime: 'runtime-a' }

test('an unchanged preparation still needs the full path', () => {
  // Nothing moved, so the caller should have skipped before asking.
  assert.equal(prepareScope(base, { ...base }), 'full')
})

test('only the spawn block changing narrows the update to spawn.ini', () => {
  assert.equal(prepareScope(base, { ...base, spawn: 'spawn-b' }), 'spawn')
})

test('a map display or runtime change forces a full update', () => {
  for (const key of ['map', 'display', 'runtime']) {
    assert.equal(prepareScope(base, { ...base, [key]: 'changed' }), 'full', key)
  }
})

test('a record from an older version forces a full update', () => {
  assert.equal(prepareScope(null, base), 'full')
})
