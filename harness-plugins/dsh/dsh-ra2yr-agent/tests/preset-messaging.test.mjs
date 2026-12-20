import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

import { TOOL_SECTIONS } from '../lib/sections.js'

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

const pluginBlock = (preset, id) => {
  const block = presetBlock(preset)
  const marker = `          - id: ${id}\n`
  const start = block.indexOf(marker)
  assert.notEqual(start, -1, `missing plugin row ${id}`)
  const rest = block.slice(start + marker.length)
  const next = rest.search(/\n {10}- id: /)
  return marker + (next < 0 ? rest : rest.slice(0, next))
}

const allowList = preset => {
  const block = pluginBlock(preset, 'tool-registry-native')
  const match = /^ {14}allow:\n((?: {16}- [a-z0-9_]+(?:\n|$))+)/m.exec(block)
  assert.ok(match, 'missing native root allow list')
  return [...match[1].matchAll(/^ {16}- ([a-z0-9_]+)$/gm)].map(result => result[1])
}

test('only one game preset remains', () => {
  assert.equal(patch.includes('- id: preset-ra2yr-host'), false)
  assert.equal(patch.includes('- id: preset-ra2yr-test'), false)
  assert.equal(patch.includes('- id: ra2yr-learning-policy'), false)
  assert.equal(patch.includes("- id: sandbox-policy\n  disabled: true"), false)
})

test('the preset mounts the tools it may use', () => {
  const ids = pluginIds('preset-ra2yr')
  for (const name of ['persona', 'agent-instructions', 'tool-registry-native', 'tool-fs',
    'tool-fs-search', 'tool-bash', 'tool-jobs', 'tool-web', 'ra2yr-tools',
    'ra2yr-game-python']) {
    assert.ok(ids.includes(name), `preset mounts ${name}`)
  }
  for (const name of ['tool-subagent-control', 'tool-skill', 'spawn_player']) {
    assert.equal(ids.includes(name), false, `preset must not mount ${name}`)
  }
})

test('the preset keeps runtime context so the Agent sees its workspace', () => {
  assert.doesNotMatch(presetBlock('preset-ra2yr'), /includeRuntimeContext/)
})

test('the preset installs a native tool root with the exact model allow list', () => {
  const block = pluginBlock('preset-ra2yr', 'tool-registry-native')
  assert.match(block, /^ {12}name: '@deepseek-ai\/dsh-tool-registry-native'$/m)
  assert.deepEqual(allowList('preset-ra2yr'), [
    'read',
    'read_image',
    'write',
    'edit',
    'glob',
    'grep',
    'bash',
    'job_output',
    'job_list',
    'job_kill',
    'web_search',
    'web_fetch',
    'mcp__ra2yr__connect_seat',
    'mcp__ra2yr__game_python',
  ])
  assert.equal(allowList('preset-ra2yr').includes('apply_patch'), false)
})

test('tool guidance sections stay aligned with the preset tool allow list', () => {
  const guidance = {
    read: 'tool:read',
    write: 'tool:write',
    edit: 'tool:edit',
    glob: 'tool:glob',
    grep: 'tool:grep',
    bash: 'tool:bash',
    job_output: 'tool:jobs',
    job_list: 'tool:jobs',
    job_kill: 'tool:jobs',
    web_search: 'tool:web_search',
    web_fetch: 'tool:web_fetch',
  }
  const expected = new Set()
  for (const name of allowList('preset-ra2yr')) {
    const section = guidance[name]
    if (section !== undefined) expected.add(section)
  }
  assert.deepEqual([...TOOL_SECTIONS].sort(), [...expected].sort())
  for (const name of ['read_image', 'mcp__ra2yr__connect_seat', 'mcp__ra2yr__game_python']) {
    assert.equal(guidance[name], undefined, `${name} has no guidance section`)
  }
  assert.equal(TOOL_SECTIONS.includes('tool:apply_patch'), false)
})

const toolNames = preset => {
  const match = /^ {14}tools:\n([\s\S]*)/m.exec(presetBlock(preset))
  assert.ok(match, `missing explicit tool list for ${preset}`)
  return [...match[1].matchAll(/^ {16}- ([a-z_]+)$/gm)].map(result => result[1])
}

test('the raw MCP allowlist is connect_seat; the adapter publishes game_python', () => {
  const names = toolNames('preset-ra2yr')
  assert.deepEqual(names, ['connect_seat'])
  const preset = presetBlock('preset-ra2yr')
  assert.match(preset, /- id: ra2yr-game-python\n {12}name: 'dsh-ra2yr-agent\/game-python'/)
  for (const name of ['register_match', 'get_seat_keys', 'list_matches', 'start_match',
    'stop_match', 'list_actions', 'stop_action', 'produce', 'place_building',
    'query_units', 'order_units']) {
    assert.equal(names.includes(name), false, `agent must not see ${name}`)
  }
})

test('the root row is bound to the game preset only', () => {
  const block = presetBlock('ra2yr-agent')
  assert.match(block, /presetId: ra2yr/)
  assert.doesNotMatch(block, /hostPresetId|hostKeepSections|denyInHost|toolPrefix/)
})
