import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { test } from 'node:test'

const dshRoot = process.env.RA2YR_TEST_DSH_ROOT
const plugin = dirname(dirname(fileURLToPath(import.meta.url)))
const installed = path => import(pathToFileURL(join(dshRoot, path)).href)

test('the bundle patch composes with the real include loader',
  { skip: !dshRoot && 'run through build.mjs test --dsh-root <checkout>' }, async () => {
  const { applyEntryPatches, parseEntryYaml } = await installed('vendor/include/lib/index.js')
  const base = parseEntryYaml(
    readFileSync(join(dshRoot, 'packages/bundle/base/cordis.patch.yml'), 'utf8'))
  const patch = parseEntryYaml(readFileSync(join(plugin, 'cordis.patch.yml'), 'utf8'))
  const warnings = []
  const rows = applyEntryPatches([], [...base, ...patch], message => warnings.push(message)).data
  assert.deepEqual(warnings, [])

  // The DSH file sandbox keeps its default row so bash and writes stay confined.
  assert.notEqual(rows.find(row => row.id === 'sandbox-policy')?.disabled, true)
  assert.equal(rows.find(row => row.name === 'dsh-ra2yr-agent/learning-policy'), undefined)

  const preset = rows.find(row => row.id === 'preset-ra2yr')
  assert.ok(preset)
  assert.equal(rows.find(row => row.id === 'preset-ra2yr-host'), undefined)
  const plugins = preset.config.plugins
  const tools = plugins.find(row => row.id === 'ra2yr-tools').config
  assert.equal(tools.serverName, 'ra2yr')
  assert.deepEqual(tools.tools, ['connect_seat'])
  for (const name of ['register_match', 'start_match', 'stop_match', 'get_seat_keys']) {
    assert.equal(tools.tools.includes(name), false, `agent list must exclude ${name}`)
  }
  for (const name of ['agent-instructions', 'tool-fs', 'tool-fs-search', 'tool-bash', 'tool-jobs',
    'tool-web', 'ra2yr-tools', 'ra2yr-game-python']) {
    assert.ok(plugins.find(row => row.id === name), `preset mounts ${name}`)
  }
  const gamePython = plugins.find(row => row.id === 'ra2yr-game-python')
  assert.equal(gamePython.name, 'dsh-ra2yr-agent/game-python')
  const native = plugins.find(row => row.id === 'tool-registry-native')
  assert.ok(native, 'preset mounts its native tool root')
  assert.equal(native.name, '@deepseek-ai/dsh-tool-registry-native')
  assert.deepEqual(native.config.allow, [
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
  assert.equal(plugins.find(row => row.id === 'tool-fs').config.applyPatch, false)
  assert.notEqual(plugins.find(row => row.id === 'persona').config.complete, true)
  const web = plugins.find(row => row.id === 'tool-web').config
  assert.equal(web.search, true)
  assert.equal(web.fetch, true)
  assert.equal(plugins.find(row => row.id === 'tool-subagent-control'), undefined)

  // The root row narrows exactly this preset; keepSections and dropSources
  // stay at the schema defaults, which the plugin applies at load time.
  const root = rows.find(row => row.id === 'ra2yr-agent')
  assert.equal(root.config.presetId, 'ra2yr')
  assert.equal(root.config.keepSections, undefined)
  assert.equal(root.config.dropSources, undefined)
})
