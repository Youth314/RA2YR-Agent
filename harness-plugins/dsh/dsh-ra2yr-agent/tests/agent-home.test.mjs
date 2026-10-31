import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import {
  ConfigConflictError, ConfigLocationError, assertConfigWritable, readStatus,
  resolveAgentHome, resolveConfigPath, runtimeLocationEnv, saveConfig,
} from '../lib/config-surface.js'

const scratch = () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-home-'))
  const repo = join(root, 'repo')
  mkdirSync(repo)
  return { root, repo, home: join(root, 'agent-home'), userHome: join(root, 'user-home') }
}

test('HOME is explicit, native and absolute, never inferred from the user environment', () => {
  const { repo, home, userHome } = scratch()
  for (const value of [undefined, '']) {
    const env = { HOME: userHome, USERPROFILE: userHome, RA2YR_AGENT_HOME: value }
    assert.throws(() => resolveAgentHome(env), ConfigLocationError)
    // Only the repository's legacy config is discoverable without an agent home.
    assert.deepEqual(resolveConfigPath(repo, env), {
      path: join(repo, 'config/game-runtime.local.json'), origin: 'default',
    })
  }
  for (const value of ['relative', '~/runtime', 'a/../runtime', join(home, '..', 'other') + '/../home']) {
    assert.throws(() => resolveConfigPath(repo, { RA2YR_AGENT_HOME: value }), ConfigLocationError)
  }
  const env = { RA2YR_AGENT_HOME: home, HOME: userHome }
  const resolved = resolveConfigPath(repo, env)
  assert.deepEqual(resolved, { path: join(home, 'config/game-runtime.local.json'), origin: 'default' })
  assert.equal(readStatus(resolved.path, resolved.origin).exists, false)
  assert.equal(existsSync(home), false)
  assert.equal(existsSync(userHome), false)
  assert.deepEqual(readdirSync(repo), [])
})

test('explicit legacy configuration remains readable even without a valid HOME', () => {
  const { root, repo, userHome } = scratch()
  const path = join(root, 'legacy.json')
  writeFileSync(path, '{"target_dir":"/legacy/game"}')
  const env = { HOME: userHome, RA2YR_AGENT_HOME: 'relative', RA2YR_GAME_CONFIG: path }
  assert.deepEqual(resolveConfigPath(repo, env), { path, origin: 'env' })
  assert.equal(readStatus(path, 'env').content.target_dir, '/legacy/game')
  assert.throws(() => saveConfig(path, readStatus(path, 'env').revision, {}, repo, env), ConfigLocationError)
  assert.equal(readFileSync(path, 'utf8'), '{"target_dir":"/legacy/game"}')
  assert.equal(existsSync(userHome), false)
})

test('save creates only an allowed config parent and preserves revision conflicts', () => {
  const { root, repo, home, userHome } = scratch()
  const env = { RA2YR_AGENT_HOME: home, HOME: userHome }
  const path = join(home, 'config/nested/game.json')
  const saved = saveConfig(path, null, { a: 1 }, repo, env)
  assert.deepEqual(JSON.parse(readFileSync(path, 'utf8')), { a: 1 })
  assert.throws(() => saveConfig(path, null, { a: 2 }, repo, env), ConfigConflictError)
  saveConfig(path, saved.revision, { a: 3 }, repo, env)
  assert.deepEqual(JSON.parse(readFileSync(path, 'utf8')), { a: 3 })
  for (const denied of [join(root, 'legacy/new.json'), join(home, 'state/new.json'),
    join(home, 'config-sibling/new.json'), join(userHome, 'config/new.json'), 'relative.json']) {
    assert.throws(() => saveConfig(denied, null, {}, repo, env), ConfigLocationError)
  }
  assert.equal(existsSync(join(root, 'legacy')), false)
  assert.equal(existsSync(join(home, 'state')), false)
  assert.equal(existsSync(join(home, 'config-sibling')), false)
  assert.equal(existsSync(userHome), false)
})

test('repository explicit saves do not require HOME; external overrides cannot bypass it', () => {
  const { root, repo, userHome } = scratch()
  const path = join(repo, 'config/custom.json')
  saveConfig(path, null, { a: 1 }, repo, { HOME: userHome })
  assert.equal(existsSync(path), true)
  const outside = join(root, 'external/config.json')
  assert.throws(() => saveConfig(outside, null, {}, repo, {
    HOME: userHome, RA2YR_GAME_CONFIG: outside,
  }), /RA2YR_AGENT_HOME/)
  assert.equal(existsSync(join(root, 'external')), false)
  assert.equal(existsSync(userHome), false)
})

test('symlink ancestors, config roots and files cannot escape either save boundary', () => {
  const { root, repo, home } = scratch()
  const outside = join(root, 'outside')
  mkdirSync(outside)
  mkdirSync(join(home, 'config'), { recursive: true })
  const env = { RA2YR_AGENT_HOME: home }
  for (const directory of [repo, join(home, 'config')]) {
    symlinkSync(outside, join(directory, 'escape'), 'dir')
    const destination = join(directory, 'escape/missing/config.json')
    assert.throws(() => saveConfig(destination, null, {}, repo, env), ConfigLocationError)
    assert.equal(existsSync(join(outside, 'missing')), false)
    // Do not normalize traversal away before checking actual filesystem ancestry.
    assert.throws(() => saveConfig(`${directory}/escape/../escaped.json`, null, {}, repo, env),
      ConfigLocationError)
    assert.equal(existsSync(join(root, 'escaped.json')), false)
    const externalFile = join(outside, 'existing.json')
    writeFileSync(externalFile, '{}')
    symlinkSync(externalFile, join(directory, 'linked.json'))
    assert.throws(() => saveConfig(join(directory, 'linked.json'), readStatus(externalFile, 'env').revision,
      { overwritten: true }, repo, env), ConfigLocationError)
    assert.equal(readFileSync(externalFile, 'utf8'), '{}')
  }
  const otherHome = join(root, 'other-home')
  mkdirSync(otherHome)
  symlinkSync(outside, join(otherHome, 'config'), 'dir')
  assert.throws(() => saveConfig(join(otherHome, 'config/new.json'), null, {}, repo,
    { RA2YR_AGENT_HOME: otherHome }), ConfigLocationError)
  symlinkSync(home, join(root, 'linked-home'), 'dir')
  assert.throws(() => resolveAgentHome({ RA2YR_AGENT_HOME: join(root, 'linked-home') }), ConfigLocationError)
  // Sidecar writes use exactly the same guard, rather than trusting explicit legacy paths.
  assert.throws(() => assertConfigWritable(join(outside, '.ra2yr-prepare.json'), repo, env), ConfigLocationError)
})

test('runtime location variables survive subprocess scrubbing without synthesizing defaults', () => {
  assert.deepEqual(runtimeLocationEnv({ HOME: '/user' }), {})
  assert.deepEqual(runtimeLocationEnv({ RA2YR_AGENT_HOME: '/runtime', RA2YR_GAME_CONFIG: '/legacy.json',
    SECRET: 'not-forwarded-by-this-helper' }), {
    RA2YR_AGENT_HOME: '/runtime', RA2YR_GAME_CONFIG: '/legacy.json',
  })
})
