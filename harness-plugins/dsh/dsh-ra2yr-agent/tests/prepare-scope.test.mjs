import assert from 'node:assert/strict'
import { test } from 'node:test'

import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { prepareFingerprint, prepareScope, prepareSections } from '../lib/prepare-scope.js'

const base = { spawn: 'spawn-a', map: 'map-a', display: 'display-a', runtime: 'runtime-a' }

test('the directory shape is a prepared input', t => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-scope-pool-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const script = join(root, 'prepare_game.py')
  writeFileSync(script, 'script')
  const pool = { instances_root: '/mnt/d/Games/pool-a', spawn: { players: [] } }
  const moved = { ...pool, instances_root: '/mnt/d/Games/pool-b' }
  const base = prepareSections(script, pool)
  assert.notEqual(prepareFingerprint(base), prepareFingerprint(prepareSections(script, moved)))
  // Changing only the pool root still requires a full pass, not a spawn rewrite.
  assert.equal(prepareScope(base, prepareSections(script, moved)), 'full')
})

test('only prepared inputs affect skip and scope; browsing directories do not', t => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-prepare-scope-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const script = join(root, 'prepare.py')
  const mapFile = join(root, 'one.map')
  const otherMap = join(root, 'two.map')
  writeFileSync(script, 'script')
  writeFileSync(mapFile, '[Map]\n[Basic]\n')
  writeFileSync(otherMap, '[Map]\n[Basic]\n')
  const config = { source_dir: '/source', target_dir: '/target', map_file: mapFile,
    spawn: { credits: 5000 }, display: { backend: 'source' } }
  const initial = prepareSections(script, config)
  const browsing = prepareSections(script, { ...config, maps_dir: '/other/maps' })
  assert.deepEqual(browsing, initial)
  assert.equal(prepareFingerprint(browsing), prepareFingerprint(initial))
  const changedSpawn = prepareSections(script, { ...config, spawn: { credits: 10000 } })
  assert.equal(prepareScope(initial, changedSpawn), 'spawn')
  assert.notEqual(prepareFingerprint(initial), prepareFingerprint(changedSpawn))
  const changedMap = prepareSections(script, { ...config, map_file: otherMap })
  assert.equal(prepareScope(initial, changedMap), 'full')
  assert.notEqual(prepareFingerprint(initial), prepareFingerprint(changedMap))
  writeFileSync(mapFile, '[Map]\n[Basic]\nName=changed\n')
  assert.notEqual(prepareSections(script, config).map, initial.map)
  writeFileSync(script, 'new script')
  assert.notEqual(prepareSections(script, config).runtime, initial.runtime)
})

test('an unchanged preparation still needs the full path', () => {
  // Nothing moved, so the caller should have skipped before asking.
  assert.equal(prepareScope(base, { ...base }), 'full')
})

test('only the spawn block changing narrows the update to the generated runtime files', () => {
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
