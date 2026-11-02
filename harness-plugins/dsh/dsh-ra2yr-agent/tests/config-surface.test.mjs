import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { LAUNCHER_NAME, MANIFEST_NAME, readStatus, resolveConfigPath } from '../lib/config-surface.js'
import { PLAYER_COLORS, RANDOM_COLOR_INDEX } from '../lib/palette.js'

/** One scratch directory per test, holding a config and a target directory. */
const scratch = () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-config-'))
  const target = join(root, 'game')
  mkdirSync(target)
  return { root, target, configPath: join(root, 'game-runtime.local.json') }
}

const writeConfig = (configPath, target, extra = {}) => {
  writeFileSync(configPath, JSON.stringify({ target_dir: target, ...extra }))
}

const GENERATED_FILES = ['spawn.ini', 'spawnmap.ini', 'instance.json', 'ra2yrcpp.json']
const digest = data => createHash('sha256').update(data).digest('hex')

/** A record that matches the generated files it lists, plus optional extra keys. */
const writeManifest = (target, extra = {}) => {
  const files = GENERATED_FILES.map((name) => {
    const data = `fixture ${name}`
    writeFileSync(join(target, name), data)
    return { file: name, sha256: digest(data) }
  })
  writeFileSync(join(target, MANIFEST_NAME), JSON.stringify({ files, ...extra }))
}

const touchLauncher = target => writeFileSync(join(target, LAUNCHER_NAME), '')

test('an environment override wins over the checkout default', () => {
  assert.deepEqual(resolveConfigPath('/repo', { RA2YR_GAME_CONFIG: '/elsewhere/config.json' }), {
    path: '/elsewhere/config.json',
    origin: 'env',
  })
  assert.deepEqual(resolveConfigPath('/repo', { RA2YR_AGENT_HOME: '/runtime' }), {
    path: '/runtime/config/game-runtime.local.json',
    origin: 'default',
  })
  assert.deepEqual(resolveConfigPath('/repo', {}), {
    path: '/repo/config/game-runtime.local.json',
    origin: 'default',
  })
})

test('a missing config reads as absent instead of throwing', () => {
  const { root, configPath } = scratch()
  const status = readStatus(configPath, 'default')
  assert.equal(status.path, configPath)
  assert.equal(status.exists, false)
  assert.equal(status.revision, null)
  assert.equal(status.content, null)
  assert.equal(status.manifest, null)
  assert.deepEqual(status.ready, { configLoadable: false, startReady: false })
  assert.ok(root.length > 0)
})

test('a prepared instance reports its revision, manifest and launcher', () => {
  const { target, configPath } = scratch()
  writeConfig(configPath, target, { spawn: { credits: 10000 } })
  writeManifest(target)
  touchLauncher(target)

  const status = readStatus(configPath, 'env')
  assert.equal(status.exists, true)
  assert.equal(status.origin, 'env')
  assert.match(status.revision ?? '', /^sha256:[0-9a-f]{64}$/)
  assert.equal(status.parseError, null)
  assert.equal(status.content?.spawn?.credits, 10000)
  assert.equal(status.manifest?.valid, true)
  assert.equal(status.manifest?.fileCount, GENERATED_FILES.length)
  assert.equal(status.manifest?.launcherExists, true)
  assert.equal(status.manifest?.generatedIntact, true)
  assert.equal(status.manifest?.prepare, null)
  assert.deepEqual(status.ready, { configLoadable: true, startReady: true })
})

test('a generated file that no longer matches the record is not startable', () => {
  for (const name of GENERATED_FILES) {
    const { target, configPath } = scratch()
    writeConfig(configPath, target)
    writeManifest(target)
    touchLauncher(target)
    if (name === 'spawn.ini') writeFileSync(join(target, name), 'tampered')
    else rmSync(join(target, name))
    const status = readStatus(configPath, 'default')
    assert.equal(status.manifest?.generatedIntact, false, name)
    assert.equal(status.ready.startReady, false, name)
  }
})

test('the recorded preparation state is read back only when complete', () => {
  const { target, configPath } = scratch()
  writeConfig(configPath, target)
  const sections = { map: 'map', spawn: 'spawn', display: 'display', runtime: 'runtime' }
  const state = { fingerprint: 'f'.repeat(64), sections }
  writeManifest(target, { prepare_state: state })
  touchLauncher(target)
  const status = readStatus(configPath, 'default')
  assert.deepEqual(status.manifest?.prepare, state)
  assert.deepEqual(status.instances[0]?.manifest?.prepare, state)
  assert.equal(status.ready.startReady, true)

  writeManifest(target, { prepare_state: { fingerprint: 'f'.repeat(64) } })
  touchLauncher(target)
  assert.equal(readStatus(configPath, 'default').manifest?.prepare, null)
})

test('a config without a preparation record is loadable but not startable', () => {
  const { target, configPath } = scratch()
  writeConfig(configPath, target)

  const status = readStatus(configPath, 'default')
  assert.equal(status.ready.configLoadable, true)
  assert.equal(status.ready.startReady, false)
  assert.equal(status.manifest?.exists, false)
})

test('an invalid document keeps the raw revision and reports the parse error', () => {
  const { configPath } = scratch()
  writeFileSync(configPath, '{ not json')

  const status = readStatus(configPath, 'default')
  assert.equal(status.exists, true)
  assert.match(status.revision ?? '', /^sha256:/)
  assert.equal(status.content, null)
  assert.notEqual(status.parseError, null)
  assert.equal(status.ready.configLoadable, false)
})

test('a relative target_dir is not treated as loadable', () => {
  const { configPath } = scratch()
  writeConfig(configPath, 'game')

  const status = readStatus(configPath, 'default')
  assert.equal(status.content?.target_dir, 'game')
  assert.equal(status.ready.configLoadable, false)
})

test('every status carries the lobby colour table', () => {
  const { configPath } = scratch()
  const status = readStatus(configPath, 'default')
  assert.equal(status.palette, PLAYER_COLORS)
  assert.equal(status.palette.length, 8)
  assert.deepEqual(status.palette.map(color => color.index), [0, 1, 2, 3, 4, 5, 6, 7])
  assert.equal(RANDOM_COLOR_INDEX, 8)
  assert.ok(status.palette.every(color => Number.isInteger(color.scheme) && color.name !== ''))
})
