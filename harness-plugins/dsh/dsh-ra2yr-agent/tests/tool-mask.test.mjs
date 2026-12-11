import assert from 'node:assert/strict'
import { test } from 'node:test'

import { PRESET_TOOL_NAMES, PresetToolMask, maskAllow } from '../lib/tool-mask.js'

test('the mask keeps the preset tools and the game namespace only', () => {
  const inherited = [
    'read', 'read_image', 'write', 'edit', 'glob', 'grep', 'bash',
    'job_output', 'job_list', 'job_kill',
    'codegraph_explore', 'web_search', 'web_fetch', 'skill', 'subagent', 'present',
    'mcp__ra2yr__connect_seat', 'mcp__ra2yr__game_python', 'mcp__github__search',
  ]
  const allow = maskAllow(inherited)
  for (const name of PRESET_TOOL_NAMES) assert.ok(allow.includes(name), `missing ${name}`)
  assert.ok(allow.includes('mcp__ra2yr__connect_seat'))
  assert.ok(allow.includes('mcp__ra2yr__game_python'))
  for (const name of ['web_search', 'web_fetch']) {
    assert.ok(allow.includes(name), `missing ${name}`)
  }
  for (const name of ['codegraph_explore', 'skill', 'subagent',
    'present', 'mcp__github__search']) {
    assert.equal(allow.includes(name), false, `leaked ${name}`)
  }
})

test('the allow list is sorted so the mask signature is stable', () => {
  const allow = maskAllow(['read', 'mcp__ra2yr__connect_seat', 'bash'])
  assert.deepEqual(allow, [...allow].sort())
})

test('an empty inherited surface stays empty', () => {
  assert.deepEqual(maskAllow([]), [])
})

/** Fake registries whose restrict() re-enters the listener like tools/change. */
function harness() {
  const calls = []
  const disposed = []
  const warnings = []
  const mask = new PresetToolMask({
    presetId: 'ra2yr',
    composed: agent => agent.preset,
    inheritedToolNames: agent => agent.names,
    restrict: (agent, allow) => {
      calls.push(allow)
      // A real restriction emits tools/change synchronously.
      mask.reconcile(agent)
      return () => { disposed.push(agent) }
    },
    warn: (message, error) => { warnings.push([message, error]) },
  })
  return { mask, calls, disposed, warnings }
}

test('a restriction that re-emits tools/change does not recurse', () => {
  const { mask, calls } = harness()
  const agent = { preset: 'ra2yr', names: ['read', 'bash'] }
  mask.reconcile(agent)
  assert.equal(calls.length, 1, 'one restriction per reconcile')
})

test('an unchanged tool surface is not restricted twice', () => {
  const { mask, calls } = harness()
  const agent = { preset: 'ra2yr', names: ['read', 'bash'] }
  mask.reconcile(agent)
  mask.reconcile(agent)
  assert.equal(calls.length, 1)
})

test('a changed tool surface replaces the previous restriction', () => {
  const { mask, calls, disposed } = harness()
  const agent = { preset: 'ra2yr', names: ['read'] }
  mask.reconcile(agent)
  agent.names = ['read', 'bash']
  mask.reconcile(agent)
  assert.equal(calls.length, 2)
  assert.deepEqual(disposed, [agent])
})

test('agents outside the preset are never restricted', () => {
  const { mask, calls, disposed } = harness()
  const standard = { preset: 'standard', names: ['read'] }
  mask.reconcile(standard)
  assert.deepEqual(calls, [])
  const agent = { preset: 'ra2yr', names: ['read'] }
  mask.reconcile(agent)
  agent.preset = 'standard'
  mask.reconcile(agent)
  assert.deepEqual(calls.length, 1)
  assert.deepEqual(disposed, [agent])
})

test('an empty surface waits for a later change instead of masking everything', () => {
  const { mask, calls } = harness()
  mask.reconcile({ preset: 'ra2yr', names: ['codegraph_explore'] })
  assert.deepEqual(calls, [])
})

test('a failed restriction is reported and does not stick', () => {
  const failures = []
  const mask = new PresetToolMask({
    presetId: 'ra2yr',
    composed: () => 'ra2yr',
    inheritedToolNames: () => ['read'],
    restrict: () => { throw new Error('nope') },
    warn: (message, error) => { failures.push([message, error]) },
  })
  assert.doesNotThrow(() => mask.reconcile({}))
  assert.equal(failures.length, 1)
  // The guard is released, so the next event retries.
  assert.doesNotThrow(() => mask.reconcile({}))
  assert.equal(failures.length, 2)
})
