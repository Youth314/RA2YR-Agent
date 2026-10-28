import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { ConfigConflictError, prepareMode, revisionOf, saveConfig } from '../lib/config-surface.js'
import { renderConfig, validateConfig } from '../lib/config-validate.js'
import { SPAWN_FIELDS } from '../lib/spawn-fields.generated.js'

const field = name => SPAWN_FIELDS.find(entry => entry.name === name)

const scratch = () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-save-'))
  return { root, configPath: join(root, 'game-runtime.local.json') }
}

const base = {
  source_dir: '/srv/ra2',
  target_dir: '/srv/ra2-prepared',
  spawner_archive: '/srv/yr-patches.zip',
  map_file: '/srv/maps/duel.map',
  artifacts_dir: '/srv/build',
  windows_python: 'C:\\Python311\\python.exe',
}

const errors = issues => issues.filter(issue => issue.severity === 'error')

test('a complete document validates clean', () => {
  assert.deepEqual(validateConfig({ ...base, spawn: { credits: 5000, crates: true } }), [])
})

test('maps_dir accepts omission, empty strings and absolute WSL paths', () => {
  assert.deepEqual(validateConfig(base), [])
  for (const maps_dir of ['', '/srv/maps', '/mnt/c/Maps', '/missing/maps']) {
    assert.deepEqual(validateConfig({ ...base, maps_dir }), [])
  }
})

test('maps_dir rejects wrong types and relative or Windows paths', () => {
  for (const maps_dir of [null, undefined, false, 0, [], {}]) {
    assert.deepEqual(errors(validateConfig({ ...base, maps_dir })).map(issue => [issue.path, issue.code]),
      [['maps_dir', 'type']])
  }
  for (const maps_dir of ['maps', './maps', '../maps', ' ', 'C:\\Maps', '\\\\server\\maps']) {
    assert.deepEqual(errors(validateConfig({ ...base, maps_dir })).map(issue => [issue.path, issue.code]),
      [['maps_dir', 'not-absolute']])
  }
})

test('unknown fields and wrong types are refused', () => {
  const issues = errors(validateConfig({ ...base, extra: 1 }))
  assert.equal(issues[0]?.code, 'unknown-key')
  assert.equal(errors(validateConfig({ ...base, source_dir: 42 }))[0]?.code, 'type')
  assert.equal(errors(validateConfig({ ...base, target_dir: 'relative/dir' }))[0]?.code, 'not-absolute')
})

test('a missing key is an error but an empty value is only a warning', () => {
  const missing = validateConfig({ ...base, map_file: undefined })
  assert.equal(errors(missing)[0]?.code, 'required')
  const empty = validateConfig({ ...base, source_dir: '' })
  assert.deepEqual(errors(empty), [])
  assert.equal(empty[0]?.code, 'empty')
})

test('display rules follow the backend', () => {
  assert.deepEqual(errors(validateConfig({ ...base, display: { backend: 'source' } })), [])
  assert.equal(
    errors(validateConfig({ ...base, display: { backend: 'source', width: 1280 } }))[0]?.code,
    'unknown-key',
  )
  assert.equal(
    errors(validateConfig({ ...base, display: { backend: 'cnc-ddraw', archive: 'relative' } }))[0]?.code,
    'not-absolute',
  )
  assert.equal(
    errors(validateConfig({ ...base, display: { backend: 'cnc-ddraw', archive: '/a.zip', width: 100 } }))[0]?.code,
    'range',
  )
})

test('spawn rules mirror the preparation step', () => {
  assert.equal(errors(validateConfig({ ...base, spawn: { unknown: 1 } }))[0]?.code, 'unknown-key')
  assert.equal(errors(validateConfig({ ...base, spawn: { credits: 1.5 } }))[0]?.code, 'type')
  assert.equal(errors(validateConfig({ ...base, spawn: { crates: 1 } }))[0]?.code, 'type')
  assert.equal(errors(validateConfig({ ...base, spawn: { name: 'x'.repeat(40) } }))[0]?.code, 'length')
  assert.equal(errors(validateConfig({ ...base, spawn: { name: 'a\nb' } }))[0]?.code, 'newline')
})

test('credits and starting units stay inside the offered ranges', () => {
  assert.deepEqual([field('credits')?.low, field('credits')?.high, field('credits')?.step],
    [5000, 30000, 1000])
  assert.deepEqual([field('unit_count')?.low, field('unit_count')?.high], [1, 10])
  assert.equal(field('credits')?.default, 10000)
  assert.equal(field('unit_count')?.default, 10)
  const spawn = value => validateConfig({ ...base, spawn: value })
  for (const credits of [5000, 10000, 30000, undefined]) {
    assert.deepEqual(errors(spawn({ credits })), [], `credits ${String(credits)}`)
  }
  for (const credits of [0, 4999, 30001, 100000]) {
    assert.equal(errors(spawn({ credits }))[0]?.code, 'range', `credits ${credits}`)
  }
  for (const unit_count of [1, 5, 10, undefined]) {
    assert.deepEqual(errors(spawn({ unit_count })), [], `unit_count ${String(unit_count)}`)
  }
  for (const unit_count of [0, 11, 100]) {
    assert.equal(errors(spawn({ unit_count }))[0]?.code, 'range', `unit_count ${unit_count}`)
  }
})

test('the slot list is validated like the preparation step', () => {
  const slots = (...entries) => ({ ...base, spawn: { players: entries } })
  const agent = { type: 'agent', color: 0, start: 0 }
  const computer = { type: 'computer', color: 1, start: 1, difficulty: 2 }

  assert.deepEqual(errors(validateConfig(slots(agent, computer))), [])
  assert.deepEqual(errors(validateConfig(slots(agent, { type: 'empty' }))), [])

  const twoAgents = errors(validateConfig(slots(agent, { ...computer, type: 'agent' })))
  assert.equal(twoAgents[0]?.code, 'count')
  assert.equal(errors(validateConfig(slots(computer)))[0]?.code, 'count')

  const duplicateColor = errors(validateConfig(slots(agent, { ...computer, color: 0 })))
  assert.equal(duplicateColor[0]?.code, 'duplicate')
  const duplicateStart = errors(validateConfig(slots(agent, { ...computer, start: 0 })))
  assert.equal(duplicateStart[0]?.code, 'duplicate')

  assert.equal(errors(validateConfig(slots(agent, { ...computer, type: 'player' })))[0]?.code, 'value')
  assert.equal(errors(validateConfig(slots(agent, { ...computer, color: 8 })))[0]?.code, 'range')
  assert.equal(errors(validateConfig(slots(agent, { ...computer, extra: 1 })))[0]?.code, 'unknown-key')
  assert.equal(errors(validateConfig(slots(agent, ...Array.from({ length: 8 }, () => ({ type: 'empty' })))))[0]?.code, 'count')
})

test('renderConfig writes two-space JSON with a trailing newline', () => {
  assert.equal(renderConfig({ a: 1 }), '{\n  "a": 1\n}\n')
})

test('the first save creates the file and reports both revisions', () => {
  const { configPath } = scratch()
  const saved = saveConfig(configPath, null, base)
  assert.equal(saved.previousRevision, null)
  assert.equal(saved.revision, revisionOf(configPath))
  assert.deepEqual(JSON.parse(readFileSync(configPath, 'utf8')), base)
})

test('a stale base revision is refused and leaves the file alone', () => {
  const { configPath } = scratch()
  const saved = saveConfig(configPath, null, base)
  assert.throws(
    () => saveConfig(configPath, null, { ...base, source_dir: '/other' }),
    (error) => error instanceof ConfigConflictError
      && error.expected === null
      && error.actual === saved.revision,
  )
  assert.deepEqual(JSON.parse(readFileSync(configPath, 'utf8')), base)
})

test('a matching revision replaces the file', () => {
  const { configPath } = scratch()
  const first = saveConfig(configPath, null, base)
  const second = saveConfig(configPath, first.revision, { ...base, spawn: { credits: 2500 } })
  assert.equal(second.previousRevision, first.revision)
  assert.notEqual(second.revision, first.revision)
  assert.deepEqual(JSON.parse(readFileSync(configPath, 'utf8')).spawn, { credits: 2500 })
})

test('prepare mode follows the target directory state', () => {
  assert.equal(prepareMode({ target_dir: '' }).mode, 'blocked')
  assert.equal(prepareMode({ target_dir: 'relative' }).mode, 'blocked')
  assert.equal(prepareMode({ target_dir: '/definitely/not/here' }).mode, 'create')

  const { root } = scratch()
  writeFileSync(join(root, 'game-runtime-manifest.json'), JSON.stringify({ files: [] }))
  assert.equal(prepareMode({ target_dir: root }).mode, 'update')

  const bare = mkdtempSync(join(tmpdir(), 'ra2yr-bare-'))
  assert.equal(prepareMode({ target_dir: bare }).mode, 'blocked')
})
