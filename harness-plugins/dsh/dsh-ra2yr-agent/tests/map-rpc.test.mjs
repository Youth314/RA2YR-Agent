import assert from 'node:assert/strict'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { MAP_METHODS, mapReply } from '../lib/map-rpc.js'
import { readMapSlots } from '../lib/config-surface.js'

const map = points => `[Map]\n[Basic]\nName=Draft map\nNumberStartingPoints=${points}\n[Waypoints]\n0=1\n1=2\n7=3\n999999999=4\n`

test('all map operations have registered method identities', () => {
  assert.deepEqual(MAP_METHODS, ['ra2yr-config/map', 'ra2yr-config/maps', 'ra2yr-config/map-preview'])
})

test('map RPC uses draft directory and map without saving, preserving saved fallbacks', t => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-map-rpc-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const small = join(root, 'small.map')
  const large = join(root, 'large.map')
  writeFileSync(small, map(2))
  writeFileSync(large, map(8))
  const saved = { map_file: small, maps_dir: root }
  assert.equal(mapReply('ra2yr-config/map', {}, saved).value.startingPoints, 2)
  assert.equal(mapReply('ra2yr-config/map', { path: large }, saved).value.startingPoints, 3)
  assert.equal(mapReply('ra2yr-config/maps', { directory: root }, null).value.maps.length, 2)
  assert.equal(mapReply('ra2yr-config/maps', {}, saved).value.maps.length, 2)
  assert.equal(mapReply('ra2yr-config/map-preview', { directory: root, path: small }, saved).value, null)
  assert.equal(saved.map_file, small)
})

test('map RPC refuses invalid payloads and relative paths', () => {
  for (const payload of [null, [], { directory: 1 }, { path: false }]) {
    assert.equal(mapReply('ra2yr-config/maps', payload, null).ok, false)
  }
  assert.equal(mapReply('ra2yr-config/maps', { directory: 'relative' }, null).ok, false)
  assert.equal(mapReply('ra2yr-config/map', { path: 'relative' }, null).ok, false)
  assert.equal(mapReply('ra2yr-config/map-preview', { directory: '/tmp' }, null).ok, false)
})

test('slot parsing bounds declarations and ignores non-player waypoint ids', () => {
  assert.deepEqual(readMapSlots('', map(999999999)), { startingPoints: 3, waypoints: [0, 1, 7] })
  assert.deepEqual(readMapSlots('', '[Waypoints]\n999999999=0\n'), { startingPoints: 0, waypoints: [] })
})
