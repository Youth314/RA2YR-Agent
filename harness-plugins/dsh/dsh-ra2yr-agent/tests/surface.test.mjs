import assert from 'node:assert/strict'
import { test } from 'node:test'

import { HOST_MAINTENANCE_TOOLS, PLAYER_READ_TOOLS } from '../lib/learning.js'
import { SurfacePolicy } from '../lib/policy.js'

const PREFIX = 'mcp__ra2yr__'
const CONFIG = { playerPresetId: 'ra2yr', hostPresetId: 'ra2yr-host', toolPrefix: PREFIX }
const READ = [...PLAYER_READ_TOOLS]
const MAINTENANCE = [...HOST_MAINTENANCE_TOOLS]
const sorted = values => [...values].sort()

/** Agent stand-in recording every restriction with its own disposal state. */
const fakeAgent = (record, onRestrict) => {
  const agent = { id: `agent-${record.length}` }
  agent.ctx = {
    tools: {
      restrict(filter) {
        // Reject before recording: a real restrict() that throws installs nothing.
        if (onRestrict !== undefined) onRestrict()
        const entry = { allow: [...(filter.allow ?? [])], deny: [...(filter.deny ?? [])], live: true }
        record.push(entry)
        return () => { entry.live = false }
      },
    },
  }
  return agent
}

/** Host facts the policy reads, with the preset and tool list under test control. */
const fakeEnvironment = ({ presetOf = () => 'ra2yr', schemasOf = () => [], agents = [] } = {}) => ({
  composedPreset: agent => presetOf(agent),
  inheritedToolNames: agent => schemasOf(agent),
  liveAgents: () => agents,
})

const liveMasks = record => record.filter(entry => entry.live).map(entry => entry.allow)

const inheritedSurface = [
  `${PREFIX}get_game_info`, `${PREFIX}query_units`, 'send_message',
  'read', 'read_image', 'glob', 'grep', 'write', 'edit', 'bash', 'skill',
  'web_search', 'web_fetch', 'spawn_player', 'spawn_teammate',
  'codegraph_explore', 'interrupt_agent',
]

test('the player mask keeps the tool prefix, read-only retrieval and communication', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    presetOf: () => 'ra2yr',
    schemasOf: () => inheritedSurface,
  }), CONFIG)
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [sorted([
    `${PREFIX}get_game_info`, `${PREFIX}query_units`, 'send_message', ...READ,
  ])])
  // No maintenance capability reaches a player, not even as an own fallback.
  const allow = liveMasks(record)[0]
  for (const name of ['write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch',
    'spawn_player', 'spawn_teammate', 'codegraph_explore']) {
    assert.equal(allow.includes(name), false, `player must not retain ${name}`)
  }
})

test('the host mask keeps maintenance tools, prefix tools and communication', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    presetOf: () => 'ra2yr-host',
    schemasOf: () => inheritedSurface,
  }), CONFIG)
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [sorted([
    `${PREFIX}get_game_info`, `${PREFIX}query_units`, 'send_message', ...MAINTENANCE,
  ])])
  const allow = liveMasks(record)[0]
  for (const name of ['read', 'read_image', 'glob', 'grep', 'write', 'edit', 'bash', 'skill',
    'web_search', 'web_fetch', 'send_message']) {
    assert.ok(allow.includes(name), `host retains ${name}`)
  }
  // Spawn is Agent-owned and remains outside the mask; the dispatch guard
  // decides whether the host may call it.
  for (const name of ['spawn_player', 'spawn_teammate', 'interrupt_agent']) {
    assert.equal(allow.includes(name), false, `host mask must not name own tool ${name}`)
  }
})

test('an Agent of another preset is left alone and loses an earlier mask', () => {
  const record = []
  let preset = 'ra2yr'
  const agent = fakeAgent(record)
  const policy = new SurfacePolicy(fakeEnvironment({
    presetOf: () => preset,
    schemasOf: () => inheritedSurface,
  }), CONFIG)
  policy.reconcile(agent)
  assert.equal(liveMasks(record).length, 1)

  preset = 'standard'
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [])

  const untouched = fakeAgent(record)
  policy.reconcile(untouched)
  assert.equal(record.length, 1, 'a non-room Agent never receives a restriction')
})

test('an empty inherited surface still receives an empty allow mask', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({ schemasOf: () => [] }), CONFIG)
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [[]])
})

test('the mask follows the inherited surface as tools register', () => {
  const record = []
  const agent = fakeAgent(record)
  let visible = []
  const policy = new SurfacePolicy(fakeEnvironment({ agents: [agent], schemasOf: () => visible }), CONFIG)

  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [[]])

  visible = [`${PREFIX}get_game_info`]
  policy.reconcileAll()
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])

  visible = [`${PREFIX}get_game_info`, `${PREFIX}produce`]
  policy.reconcileAll()
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, `${PREFIX}produce`]])
  // Restrictions intersect, so replacing a mask must lift the old one.
  assert.equal(record.filter(entry => entry.live).length, 1)
})

test('an unchanged allow list is not re-applied', () => {
  const record = []
  const agent = fakeAgent(record)
  const policy = new SurfacePolicy(fakeEnvironment({
    agents: [agent],
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  policy.reconcile(agent)
  policy.reconcileAll()
  assert.equal(record.length, 1)
})

test('forget and dispose release only the masks they own', () => {
  const record = []
  const agents = []
  const policy = new SurfacePolicy(fakeEnvironment({
    agents,
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  const first = fakeAgent(record)
  const second = fakeAgent(record)
  agents.push(first, second)
  policy.reconcileAll()
  assert.equal(liveMasks(record).length, 2)

  policy.forget(first)
  assert.equal(record.filter(entry => entry.live).length, 1)

  policy.dispose()
  assert.deepEqual(liveMasks(record), [])
})

test('restricting re-enters reconciliation without recursing', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  // `restrict()` announces a registry change from inside the reconciliation;
  // without the re-entrancy guard this recurses until the stack is exhausted.
  const agent = fakeAgent(record, () => { policy.reconcileAll() })
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])
})

test('a rejected restrict propagates and keeps the previous mask', () => {
  const record = []
  let reject = false
  const agent = fakeAgent(record, () => {
    if (reject) throw new Error('unknown global tool')
  })
  let visible = [`${PREFIX}get_game_info`]
  const policy = new SurfacePolicy(fakeEnvironment({ schemasOf: () => visible }), CONFIG)
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])

  reject = true
  visible = [`${PREFIX}get_game_info`, `${PREFIX}not_registered`]
  assert.throws(() => policy.reconcile(agent), /unknown global tool/)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]],
    'failed install leaves the old mask in force')

  // A later reconciliation still works once the registry settles.
  reject = false
  visible = [`${PREFIX}get_game_info`]
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])
  assert.equal(record.filter(entry => entry.live).length, 1)
})

test('a rejected first mask is surfaced rather than swallowed', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  const rejecting = {
    ctx: { tools: { restrict() { throw new Error('unknown global tool') } } },
  }
  assert.throws(() => policy.reconcile(rejecting), /unknown global tool/)
  assert.deepEqual(liveMasks(record), [])

  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])
})
