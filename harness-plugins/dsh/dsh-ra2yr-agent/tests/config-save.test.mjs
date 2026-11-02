import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import {
  ConfigConflictError, MANIFEST_NAME, prepareMode, readStatus, revisionOf, saveConfig,
} from '../lib/config-surface.js'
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

test('cpu_affinity is optional and validated', () => {
  assert.deepEqual(validateConfig(base), [])
  for (const cpu_affinity of [{}, { enabled: false }, { cores: [0, 2] },
    { enabled: true, cores: [0] }]) {
    assert.deepEqual(validateConfig({ ...base, cpu_affinity }), [])
  }
  for (const cpu_affinity of [false, [], 'on', { enabled: 'no' }, { cores: [] }, { cores: [1, 1] },
    { cores: [63] }, { cores: [1.5] }, { extra: 1 }]) {
    assert.notDeepEqual(errors(validateConfig({ ...base, cpu_affinity })), [],
      `cpu_affinity ${JSON.stringify(cpu_affinity)} must be refused`)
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
  // The release archive is optional: the DLL is built from the vendored source.
  assert.deepEqual(errors(validateConfig({ ...base, display: { backend: 'cnc-ddraw' } })), [])
  assert.deepEqual(errors(validateConfig({ ...base, display: { backend: 'cnc-ddraw', archive: '' } })), [])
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
  assert.deepEqual([field('unit_count')?.low, field('unit_count')?.high], [0, 10])
  assert.equal(field('credits')?.default, 10000)
  assert.equal(field('unit_count')?.default, 10)
  const spawn = value => validateConfig({ ...base, spawn: value })
  for (const credits of [5000, 10000, 30000, undefined]) {
    assert.deepEqual(errors(spawn({ credits })), [], `credits ${String(credits)}`)
  }
  for (const credits of [0, 4999, 30001, 100000]) {
    assert.equal(errors(spawn({ credits }))[0]?.code, 'range', `credits ${credits}`)
  }
  for (const unit_count of [0, 5, 10, undefined]) {
    assert.deepEqual(errors(spawn({ unit_count })), [], `unit_count ${String(unit_count)}`)
  }
  for (const unit_count of [-1, 11, 100]) {
    assert.equal(errors(spawn({ unit_count }))[0]?.code, 'range', `unit_count ${unit_count}`)
  }
})

test('the slot list is validated like the preparation step', () => {
  const slots = (...entries) => ({ ...base, spawn: { players: entries } })
  const agent = { type: 'agent', color: 0, start: 0 }
  const computer = { type: 'computer', color: 1, start: 1, difficulty: 2 }

  assert.deepEqual(errors(validateConfig(slots(agent, computer))), [])
  assert.deepEqual(errors(validateConfig(slots(agent, { type: 'empty' }))), [])

  // Several agent slots are the whole point of a match; a match without one is not.
  assert.deepEqual(errors(validateConfig(slots(agent, { ...computer, type: 'agent' }))), [])
  assert.equal(errors(validateConfig(slots(computer)))[0]?.code, 'count')
  assert.equal(errors(validateConfig(slots({ type: 'agent', name: '' })))[0]?.code, 'type')
  assert.equal(errors(validateConfig(slots({ type: 'agent', name: 'x'.repeat(40) })))[0]?.code, 'length')
  assert.equal(errors(validateConfig(slots({ type: 'agent', udp_port: 0 })))[0]?.code, 'type')
  assert.deepEqual(errors(validateConfig(slots({ type: 'agent', name: 'Alpha', udp_port: 1240 }))), [])

  const duplicateColor = errors(validateConfig(slots(agent, { ...computer, color: 0 })))
  assert.equal(duplicateColor[0]?.code, 'duplicate')
  const duplicateStart = errors(validateConfig(slots(agent, { ...computer, start: 0 })))
  assert.equal(duplicateStart[0]?.code, 'duplicate')

  assert.equal(errors(validateConfig(slots(agent, { ...computer, type: 'player' })))[0]?.code, 'value')
  assert.equal(errors(validateConfig(slots(agent, { ...computer, color: 8 })))[0]?.code, 'range')
  assert.equal(errors(validateConfig(slots(agent, { ...computer, extra: 1 })))[0]?.code, 'unknown-key')
  assert.equal(errors(validateConfig(slots(agent, ...Array.from({ length: 8 }, () => ({ type: 'empty' })))))[0]?.code, 'count')
})

test('an instances list replaces target_dir for a whole match', () => {
  const { target_dir: _ignored, ...shared } = base
  const match = {
    ...shared,
    spawn: { players: [{ type: 'agent', color: 0, start: 0 }, { type: 'agent', color: 1, start: 1 }] },
    instances: [{ target_dir: '/mnt/d/Games/inst-a' }, { target_dir: '/mnt/d/Games/inst-b', port: 15000 }],
  }
  assert.deepEqual(validateConfig(match), [])

  // A match file without target_dir is expected; both at once is not.
  assert.equal(errors(validateConfig({ ...match, target_dir: '/mnt/d/Games/inst-a' }))[0]?.code, 'conflict')

  // One directory per agent slot.
  const short = { ...match, instances: [{ target_dir: '/mnt/d/Games/inst-a' }] }
  assert.equal(errors(validateConfig(short))[0]?.code, 'count')

  const relative = { ...match, instances: [{ target_dir: 'inst-a' }, { target_dir: '/mnt/d/Games/inst-b' }] }
  assert.equal(errors(validateConfig(relative))[0]?.code, 'not-absolute')

  const duplicate = {
    ...match,
    instances: [{ target_dir: '/mnt/d/Games/inst-a' }, { target_dir: '/mnt/d/Games/inst-a' }],
  }
  assert.equal(errors(validateConfig(duplicate))[0]?.code, 'duplicate')

  const badPort = {
    ...match,
    instances: [{ target_dir: '/mnt/d/Games/inst-a', port: 70000 }, { target_dir: '/mnt/d/Games/inst-b' }],
  }
  assert.equal(errors(validateConfig(badPort))[0]?.code, 'type')

  const unknown = {
    ...match,
    instances: [{ target_dir: '/mnt/d/Games/inst-a', seat: 0 }, { target_dir: '/mnt/d/Games/inst-b' }],
  }
  assert.equal(errors(validateConfig(unknown))[0]?.code, 'unknown-key')

  const empty = { ...match, instances: [] }
  assert.equal(errors(validateConfig(empty))[0]?.code, 'count')
})

test('UDP ports are unique across explicit values and defaults', () => {
  const players = (...entries) => ({ spawn: { players: entries } })
  assert.deepEqual(errors(validateConfig({ ...base, ...players(
    { type: 'agent', color: 0, start: 0, udp_port: 1234 },
    { type: 'agent', color: 1, start: 1, udp_port: 1234 }) }))
    .map(issue => [issue.path, issue.code]), [['spawn.players[1].udp_port', 'duplicate']])
  // An explicit value colliding with the first seat's default.
  assert.deepEqual(errors(validateConfig({ ...base, ...players(
    { type: 'agent', color: 0, start: 0 },
    { type: 'agent', color: 1, start: 1, udp_port: 1234 }) }))
    .map(issue => [issue.path, issue.code]), [['spawn.players[1].udp_port', 'duplicate']])
  assert.deepEqual(errors(validateConfig({ ...base, ...players(
    { type: 'agent', color: 0, start: 0 },
    { type: 'agent', color: 1, start: 1 }) })), [])
})

test('service ports must be unique and leave room for every seat', () => {
  const { target_dir: _ignored, ...shared } = base
  const spawn = { players: [{ type: 'agent', color: 0, start: 0 },
    { type: 'agent', color: 1, start: 1 }] }
  const doc = entries => ({ ...shared, spawn, instances: entries })
  assert.deepEqual(validateConfig(doc([
    { target_dir: '/mnt/d/Games/inst-a' }, { target_dir: '/mnt/d/Games/inst-b' }])), [])
  // An explicit port equal to another seat's derived port.
  assert.deepEqual(errors(validateConfig(doc([
    { target_dir: '/mnt/d/Games/inst-a' },
    { target_dir: '/mnt/d/Games/inst-b', port: 14521 }])))
    .map(issue => [issue.path, issue.code]), [['instances[1].port', 'duplicate']])
  assert.deepEqual(errors(validateConfig(doc([
    { target_dir: '/mnt/d/Games/inst-a', port: 15000 },
    { target_dir: '/mnt/d/Games/inst-b', port: 15000 }])))
    .map(issue => [issue.path, issue.code]), [['instances[1].port', 'duplicate']])
  // The last derived port must stay inside the range.
  assert.deepEqual(errors(validateConfig({ ...doc([
    { target_dir: '/mnt/d/Games/inst-a' },
    { target_dir: '/mnt/d/Games/inst-b' }]), port: 65535 }))
    .map(issue => [issue.path, issue.code]), [['instances[1].port', 'range']])
})

test('a single directory must play one of the described agent slots', () => {
  const one = { ...base, spawn: { players: [{ type: 'agent' }] } }
  assert.deepEqual(validateConfig({ ...one, seat: 0 }), [])
  assert.deepEqual(errors(validateConfig({ ...one, seat: 1 })).map(issue => [issue.path, issue.code]),
    [['seat', 'range']])
  // A pool derives the seat from the position, so the top-level value is ignored.
  const { target_dir: _ignored, ...shared } = base
  assert.deepEqual(validateConfig({ ...shared, instances_root: '/mnt/d/Games/pool',
    seat: 3, spawn: { players: [{ type: 'agent' }] } }), [])
})

test('the pool base port must leave room for every seat', () => {
  const { target_dir: _ignored, ...shared } = base
  const spawn = { players: [{ type: 'agent', color: 0, start: 0 },
    { type: 'agent', color: 1, start: 1 }] }
  const doc = { ...shared, instances_root: '/mnt/d/Games/pool', port: 65535, spawn }
  assert.deepEqual(errors(validateConfig(doc)).map(issue => [issue.path, issue.code]),
    [['port', 'range']])
  assert.deepEqual(validateConfig({ ...doc, port: 65534 }), [])
})

test('a pool root names the seat directories instead of listing them', () => {
  const { target_dir: _ignored, ...shared } = base
  const match = { ...shared, instances_root: '/mnt/d/Games/ra2yr-instances' }
  assert.deepEqual(validateConfig(match), [])

  assert.equal(errors(validateConfig({ ...match, target_dir: '/mnt/d/Games/x' }))[0]?.code, 'conflict')
  assert.equal(errors(validateConfig({ ...match, instances: [{ target_dir: '/mnt/d/Games/x' }] }))[0]?.code,
    'conflict')
  assert.equal(errors(validateConfig({ ...match, instances_root: 'relative' }))[0]?.code, 'not-absolute')
  assert.equal(errors(validateConfig({ ...match, instances_root: '' }))[0]?.code, 'required')

  // The agent count drives how many directories the pool is expected to hold,
  // so an agents-only match needs no directory bookkeeping at all.
  const twoAgents = {
    ...match,
    spawn: { players: [{ type: 'agent', color: 0, start: 0 }, { type: 'agent', color: 1, start: 1 }] },
  }
  assert.deepEqual(validateConfig(twoAgents), [])
})

test('renderConfig writes two-space JSON with a trailing newline', () => {
  assert.equal(renderConfig({ a: 1 }), '{\n  "a": 1\n}\n')
})

test('a match is prepared only when every seat directory is ready', () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-match-'))
  const a = join(root, 'inst-a')
  const b = join(root, 'inst-b')
  const match = { instances: [{ target_dir: a }, { target_dir: b, port: 15000 }] }

  assert.deepEqual(prepareMode(match), { mode: 'create', reason: null })

  // A pool mixes prepared and missing directories; one run handles both.
  mkdirSync(a)
  writeFileSync(join(a, MANIFEST_NAME), JSON.stringify({ files: [] }))
  assert.deepEqual(prepareMode(match), { mode: 'update', reason: null })

  mkdirSync(b)
  writeFileSync(join(b, MANIFEST_NAME), JSON.stringify({ files: [] }))
  assert.deepEqual(prepareMode(match), { mode: 'update', reason: null })

  // A directory that exists without a record is never taken over.
  const stray = join(root, 'inst-c')
  mkdirSync(stray)
  assert.equal(prepareMode({ instances: [{ target_dir: a }, { target_dir: stray }] }).mode, 'blocked')

  assert.equal(prepareMode({ instances: [] }).mode, 'blocked')
  assert.equal(prepareMode({ instances: [{ target_dir: 'relative' }] }).mode, 'blocked')
})

test('status reports every seat directory of a match', () => {
  const { root, configPath } = scratch()
  const a = join(root, 'inst-a')
  const b = join(root, 'inst-b')
  writeFileSync(configPath, JSON.stringify({
    ...base,
    target_dir: undefined,
    instances: [{ target_dir: a }, { target_dir: b }],
  }))

  const status = readStatus(configPath, 'env')
  assert.deepEqual(status.instances.map(instance => instance.targetDir), [a, b])
  assert.equal(status.ready.configLoadable, true)
  assert.equal(status.ready.startReady, false)
})

test('the first save creates the file and reports both revisions', () => {
  const { root, configPath } = scratch()
  const saved = saveConfig(configPath, null, base, root, {})
  assert.equal(saved.previousRevision, null)
  assert.equal(saved.revision, revisionOf(configPath))
  assert.deepEqual(JSON.parse(readFileSync(configPath, 'utf8')), base)
})

test('a stale base revision is refused and leaves the file alone', () => {
  const { root, configPath } = scratch()
  const saved = saveConfig(configPath, null, base, root, {})
  assert.throws(
    () => saveConfig(configPath, null, { ...base, source_dir: '/other' }, root, {}),
    (error) => error instanceof ConfigConflictError
      && error.expected === null
      && error.actual === saved.revision,
  )
  assert.deepEqual(JSON.parse(readFileSync(configPath, 'utf8')), base)
})

test('a matching revision replaces the file', () => {
  const { root, configPath } = scratch()
  const first = saveConfig(configPath, null, base, root, {})
  const second = saveConfig(configPath, first.revision, { ...base, spawn: { credits: 2500 } }, root, {})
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
