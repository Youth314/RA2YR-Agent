import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const patch = readFileSync(new URL('../cordis.patch.yml', import.meta.url), 'utf8')

const presetBlock = id => {
  const marker = `    - id: ${id}\n`
  const start = patch.indexOf(marker)
  assert.notEqual(start, -1, `missing preset row ${id}`)
  const next = patch.indexOf('\n    - id: ', start + marker.length)
  return patch.slice(start, next < 0 ? undefined : next)
}

const pluginIds = preset => [...presetBlock(preset).matchAll(/^ {10}- id: ([a-z0-9-]+)$/gm)]
  .map(result => result[1])

test('only one game preset remains', () => {
  assert.equal(patch.includes('- id: preset-ra2yr-host'), false)
  assert.equal(patch.includes('- id: preset-ra2yr-test'), false)
  assert.equal(patch.includes('- id: ra2yr-learning-policy'), false)
  assert.equal(patch.includes("- id: sandbox-policy\n  disabled: true"), false)
})

test('the preset mounts the workspace tools it may use', () => {
  const ids = pluginIds('preset-ra2yr')
  for (const name of ['persona', 'agent-instructions', 'tool-fs', 'tool-fs-search',
    'tool-bash', 'tool-jobs', 'ra2yr-tools']) {
    assert.ok(ids.includes(name), `preset mounts ${name}`)
  }
  for (const name of ['tool-subagent-control', 'tool-skill', 'tool-web', 'spawn_player']) {
    assert.equal(ids.includes(name), false, `preset must not mount ${name}`)
  }
})

test('the preset keeps runtime context so the Agent sees its workspace', () => {
  assert.doesNotMatch(presetBlock('preset-ra2yr'), /includeRuntimeContext/)
})

const toolNames = preset => {
  const match = /^ {14}tools:\n([\s\S]*)/m.exec(presetBlock(preset))
  assert.ok(match, `missing explicit tool list for ${preset}`)
  return [...match[1].matchAll(/^ {16}- ([a-z_]+)$/gm)].map(result => result[1])
}

test('agent-facing MCP list is the migrated surface', () => {
  const names = toolNames('preset-ra2yr')
  assert.deepEqual(names.slice(0, 2), ['connect_seat', 'game_python'])
  assert.deepEqual(names, ['connect_seat', 'game_python', 'launch_chronosphere',
    'list_actions', 'stop_action'])
  for (const name of ['register_match', 'get_seat_keys', 'list_matches', 'start_match',
    'stop_match', 'produce', 'place_building', 'query_units', 'order_units']) {
    assert.equal(names.includes(name), false, `agent must not see ${name}`)
  }
})

test('the root row narrows the game preset only', () => {
  const block = presetBlock('ra2yr-agent')
  assert.match(block, /presetId: ra2yr/)
  assert.doesNotMatch(block, /hostPresetId|hostKeepSections|denyInHost|toolPrefix/)
})
