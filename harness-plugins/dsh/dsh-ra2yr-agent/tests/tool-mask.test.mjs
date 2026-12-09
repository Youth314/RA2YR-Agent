import assert from 'node:assert/strict'
import { test } from 'node:test'

import { PRESET_TOOL_NAMES, maskAllow } from '../lib/tool-mask.js'

test('the mask keeps the preset tools and the game namespace only', () => {
  const inherited = [
    'read', 'read_image', 'write', 'edit', 'glob', 'grep', 'bash', 'job_output', 'job_list', 'job_kill',
    'codegraph_explore', 'web_search', 'web_fetch', 'skill', 'subagent', 'present',
    'mcp__ra2yr__connect_seat', 'mcp__ra2yr__game_python', 'mcp__github__search',
  ]
  const allow = maskAllow(inherited)
  for (const name of PRESET_TOOL_NAMES) assert.ok(allow.includes(name), `missing ${name}`)
  assert.ok(allow.includes('mcp__ra2yr__connect_seat'))
  assert.ok(allow.includes('mcp__ra2yr__game_python'))
  for (const name of ['codegraph_explore', 'web_search', 'web_fetch', 'skill', 'subagent',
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
