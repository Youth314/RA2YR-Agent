import assert from 'node:assert/strict'
import { test } from 'node:test'

import { SurfacePolicy } from '../lib/policy.js'

const PREFIX = 'mcp__ra2yr__'
const CONFIG = { presetIds: ['ra2yr', 'ra2yr-host'], toolPrefix: PREFIX }

/** Agent stand-in recording every restriction with its own disposal state. */
const fakeAgent = (record, onRestrict) => {
  const agent = { id: `agent-${record.length}` }
  agent.ctx = {
    tools: {
      restrict(filter) {
        const entry = { allow: [...(filter.allow ?? [])], deny: [...(filter.deny ?? [])], live: true }
        record.push(entry)
        if (onRestrict !== undefined) onRestrict()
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

test('a preset Agent keeps only the server tools it inherits', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`, 'read', `${PREFIX}query_units`],
  }), CONFIG)
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, `${PREFIX}query_units`, 'read']])
})

test('player and host masks retain send_message among inherited tools', () => {
  for (const preset of CONFIG.presetIds) {
    const record = []
    const policy = new SurfacePolicy(fakeEnvironment({
      presetOf: () => preset,
      schemasOf: () => [`${PREFIX}get_game_info`, 'send_message', 'interrupt_agent', 'read'],
    }), CONFIG)
    policy.reconcile(fakeAgent(record))
    assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, 'read', 'send_message']])
  }
})

test('an Agent of another preset is left alone', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    presetOf: () => 'standard',
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [])
})

test('the mask follows the server tools as they register', () => {
  const record = []
  const agent = fakeAgent(record)
  let visible = []
  const policy = new SurfacePolicy(fakeEnvironment({ agents: [agent], schemasOf: () => visible }), CONFIG)

  policy.reconcile(agent)
  // No tools yet: keep an empty allow mask, never fall back to a broad view.
  assert.deepEqual(liveMasks(record), [[]])

  visible = [`${PREFIX}get_game_info`]
  policy.reconcileAll()
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])

  visible = [`${PREFIX}get_game_info`, `${PREFIX}produce`]
  policy.reconcileAll()
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, `${PREFIX}produce`]])
  // Replacing a mask must dispose the old one: restrictions intersect.
  assert.equal(record.filter(entry => entry.live).length, 1)
})

test('an unchanged tool list is not re-applied', () => {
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

test('a disposed Agent loses its mask while the rest keep theirs', () => {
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
  assert.deepEqual(record.filter(entry => entry.live).length, 1)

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

test('releasing an Agent denies the game tools and reveals the rest', () => {
  const record = []
  let schemas = [`${PREFIX}get_game_info`, 'read', 'bash']
  const agent = fakeAgent(record)
  const policy = new SurfacePolicy(fakeEnvironment({ schemasOf: () => schemas }), CONFIG)
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, 'read']])

  policy.release(agent)
  assert.equal(policy.isReleased(agent), true)
  // The battle mask is gone; the new allow list keeps only editing tools.
  assert.deepEqual(record.at(-1).allow, ['bash', 'read'])
  assert.deepEqual(liveMasks(record), [['bash', 'read']])

  // Later registry changes reconcile the review list without restoring games.
  schemas = [`${PREFIX}get_game_info`, `${PREFIX}query_units`, 'read']
  policy.reconcile(agent)
  assert.deepEqual(liveMasks(record), [['read']])
})

test('restoring a released Agent masks it again', () => {
  const record = []
  const agent = fakeAgent(record)
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`, `${PREFIX}query_units`],
    agents: [agent],
  }), CONFIG)
  policy.reconcile(agent)
  policy.release(agent)
  policy.restore(agent)
  assert.equal(policy.isReleased(agent), false)
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`, `${PREFIX}query_units`]])
  assert.equal(record.at(-1).deny.length, 0)
})

test('a disposed Agent stops being tracked as released', () => {
  const record = []
  const agent = fakeAgent(record)
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  policy.reconcile(agent)
  policy.release(agent)
  policy.forget(agent)
  assert.equal(policy.isReleased(agent), false)
})

test('a rejected restrict propagates rather than silently exposing tools', () => {
  const record = []
  const policy = new SurfacePolicy(fakeEnvironment({
    schemasOf: () => [`${PREFIX}get_game_info`],
  }), CONFIG)
  const rejecting = {
    ctx: { tools: { restrict() { throw new Error('unknown global tool') } } },
  }
  assert.throws(() => policy.reconcile(rejecting), /unknown global tool/)
  assert.deepEqual(liveMasks(record), [])

  // A later reconciliation still works once the registry settles.
  policy.reconcile(fakeAgent(record))
  assert.deepEqual(liveMasks(record), [[`${PREFIX}get_game_info`]])
})
