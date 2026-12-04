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

const MAINTENANCE_PLUGINS = ['tool-bash', 'skill-filesystem', 'tool-skill', 'tool-web']

for (const preset of ['preset-ra2yr', 'preset-ra2yr-host']) {
  test(`${preset} mounts DSH subagent control tools in its own scope`, () => {
    const block = presetBlock(preset)
    assert.match(block, /^\s+name: '@deepseek-ai\/dsh-tool-subagent-control'$/m)
  })
}

test('the player preset mounts no maintenance plugin: no write, command, skill or web row', () => {
  const ids = pluginIds('preset-ra2yr')
  for (const name of MAINTENANCE_PLUGINS) {
    assert.equal(ids.includes(name), false, `player preset must not mount ${name}`)
  }
  for (const name of ['agent-instructions', 'tool-fs', 'tool-fs-search', 'ra2yr-tools']) {
    assert.ok(ids.includes(name), `player preset mounts ${name}`)
  }
  assert.ok(ids.includes('ra2yr-subagent-control'))
})

test('the host preset mounts every maintenance plugin and native search/fetch', () => {
  const ids = pluginIds('preset-ra2yr-host')
  for (const name of MAINTENANCE_PLUGINS) {
    assert.ok(ids.includes(name), `host preset mounts ${name}`)
  }
  for (const name of ['agent-instructions', 'tool-fs', 'tool-fs-search', 'ra2yr-tools']) {
    assert.ok(ids.includes(name), `host preset mounts ${name}`)
  }
  const block = presetBlock('preset-ra2yr-host')
  assert.match(block, /- id: tool-web\n\s+name: '@deepseek-ai\/dsh-tool-web'\n\s+config:\n\s+search: true\n\s+fetch: true/)
  assert.doesNotMatch(block, /dsh-tool-browser|browser-use/)
})

const toolNames = preset => {
  const match = /^ {14}tools:\n((?:^ {16}- [a-z_]+\n)+)/m.exec(presetBlock(preset))
  assert.ok(match, `missing explicit tool list for ${preset}`)
  return [...match[1].matchAll(/^ {16}- ([a-z_]+)$/gm)].map(result => result[1])
}

test('player preset MCP list is limited to seat claim and gameplay tools', () => {
  assert.deepEqual(toolNames('preset-ra2yr'), [
    'connect_seat', 'clear_group', 'control_production', 'get_game_info',
    'get_map_cells', 'get_player_state', 'get_production_state',
    'launch_chronosphere', 'launch_superweapon', 'list_actions', 'list_buildable',
    'order_units',
    'order_units_to_cell', 'order_units_to_target', 'place_building', 'produce',
    'query_buildings', 'query_groups', 'query_units', 'redeploy_building',
    'sell_buildings', 'set_building_repair', 'set_group', 'set_primary_factory',
    'set_rally_point', 'stop_action', 'unload_building',
  ])
})

test('host preset MCP list contains lifecycle tools only', () => {
  assert.deepEqual(toolNames('preset-ra2yr-host'), [
    'register_match', 'get_seat_keys', 'list_matches', 'start_match', 'stop_match',
    'reload_actions',
    'sync_actions',
  ])
})
