import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { test } from 'node:test'

import { SurfacePolicy } from '../lib/policy.js'
import { roleToolDenial } from '../lib/learning.js'

const dshRoot = process.env.RA2YR_TEST_DSH_ROOT
const plugin = dirname(dirname(fileURLToPath(import.meta.url)))
const installed = path => import(pathToFileURL(join(dshRoot, path)).href)
const options = { skip: !dshRoot && 'run through build.mjs test --dsh-root <checkout>' }
const prefix = 'mcp__ra2yr__'
const lifecycle = [`${prefix}connect_game`, `${prefix}start_game`, `${prefix}disconnect_game`]
const gameplay = [`${prefix}query_units`, `${prefix}move_units`]
const retrieval = ['read', 'read_image', 'glob', 'grep']
const editing = ['bash', 'write', 'edit', 'skill']
const web = ['web_search', 'web_fetch']
const unrelated = ['codegraph_explore', 'codex_image_generate', 'spawn_agent', 'interrupt_agent']
const sorted = values => [...values].sort()

/** Real registry and Cordis scope chain, following DSH's tools/tests/scoped harness. */
async function mount(t) {
  const [{ Context }, { SystemPrompt }, { ToolRuntime }, scopeApi] = await Promise.all([
    installed('vendor/cordis/lib/index.js'),
    installed('packages/core/system-prompt/lib/index.js'),
    installed('packages/core/tools/lib/index.js'),
    installed('packages/core/scope/lib/index.js'),
  ])
  const scratchParent = join(plugin, 'build', 'tmp')
  mkdirSync(scratchParent, { recursive: true })
  const scratch = mkdtempSync(join(scratchParent, 'surface-scopes-'))
  const ctx = new Context()
  t.after(async () => {
    try { await ctx.fiber.dispose() } finally {
      assert.equal(dirname(scratch), scratchParent)
      assert.ok(scratch.startsWith(join(scratchParent, 'surface-scopes-')))
      rmSync(scratch, { recursive: true, force: true })
    }
  })
  await ctx.plugin(SystemPrompt, {})
  await ctx.plugin(ToolRuntime)
  const { createScope, bindScopeParent, scopeOf, scopeParentOf } = scopeApi
  const executed = []
  const rootDisposers = new Map()
  const register = (owner, name) => owner.tools.register({
    name, description: `isolated fixture ${name}`,
    parameters: { type: 'object', properties: {} },
    output: { schema: { type: 'string' }, render: (_args, value) => [{ type: 'text', text: value }] },
    async execute() { executed.push(name); return `ran:${name}` },
  })
  async function scope(key) {
    let result
    // Scope holders must inherit the minter's dependency API, just as AgentLoop does.
    await ctx.plugin(Object.assign(inner => { result = createScope(inner, key) },
      { inject: ['tools', 'systemPrompt'] }))
    return result
  }
  const presets = new Map()
  for (const id of ['standard', 'ra2yr-host', 'ra2yr']) {
    const key = { preset: id }
    presets.set(id, { key, scope: await scope(key) })
  }
  // Root and preset registrations are both inherited by Agent scopes. The role
  // mask is what keeps maintenance tools away from a player, so the fixture
  // gives both roles the same inherited surface.
  for (const name of [...retrieval, ...editing, ...web, ...unrelated, 'send_message']) {
    rootDisposers.set(name, register(ctx, name))
  }
  for (const name of lifecycle) register(presets.get('ra2yr-host').scope.ctx, name)
  for (const name of gameplay) register(presets.get('ra2yr').scope.ctx, name)
  const agents = []
  async function agent(id, preset, ownSpawn = false) {
    // The actual scope key is the Agent object, not its session id or context.
    const agent = { id, session: { id, header: Object.freeze({ cwd: scratch }) } }
    const binding = bindScopeParent(agent, presets.get(preset).key)
    agent.ctx = (await scope(agent)).ctx
    assert.equal(scopeOf(agent.ctx), agent)
    if (ownSpawn) register(agent.ctx, 'spawn_player')
    agents.push(agent)
    return { agent, rebind(next) { binding.rebind(presets.get(next).key) } }
  }
  const names = agent => ctx.tools.schemas(agent).map(tool => tool.name).sort()
  const environment = {
    composedPreset: agent => scopeParentOf(scopeOf(agent.ctx))?.preset,
    inheritedToolNames: agent => ctx.tools.schemas(scopeParentOf(scopeOf(agent.ctx))).map(tool => tool.name),
    liveAgents: () => agents,
  }
  const policy = new SurfacePolicy(environment, {
    playerPresetId: 'ra2yr', hostPresetId: 'ra2yr-host', toolPrefix: prefix,
  })
  t.after(() => policy.dispose())
  ctx.on('tools/change', () => policy.reconcileAll())
  // Same monotonic dispatch boundary used by the root plugin, without the
  // learning sandbox checks that have their own tests.
  ctx.tools.guard(exec => {
    const role = environment.composedPreset(exec.agent)
    if (role !== 'ra2yr' && role !== 'ra2yr-host') return undefined
    const roomRole = role === 'ra2yr-host' ? 'host' : 'player'
    return roleToolDenial(exec.name, exec.arguments, roomRole, prefix)
      ?? (exec.name === 'spawn_player' && roomRole !== 'host' ? '仅主持可派生玩家。' : undefined)
  })
  let call = 0
  const execute = (agent, name) => ctx.tools.execute({
    signal: new AbortController().signal, callId: `surface-${++call}`, name, arguments: {}, agent,
  })
  return { ctx, presets, agent, names, environment, policy, register, executed, execute }
}

const hostBattle = sorted([...retrieval, ...editing, ...web, 'send_message', ...lifecycle, 'spawn_player'])
const playerBattle = sorted([...retrieval, ...gameplay, 'send_message'])
const standardSurface = sorted([...retrieval, ...editing, ...web, ...unrelated, 'send_message'])

test('role masks show editing and web tools to the host but not to the player', options, async t => {
  const h = await mount(t)
  const host = await h.agent('mask-host', 'ra2yr-host', true)
  const player = await h.agent('mask-player', 'ra2yr')
  const standard = await h.agent('mask-standard', 'standard', true)
  h.policy.reconcileAll()

  assert.deepEqual(h.names(host.agent), hostBattle)
  for (const name of [...editing, ...web]) assert.ok(h.names(host.agent).includes(name))

  assert.deepEqual(h.names(player.agent), playerBattle)
  for (const name of [...editing, ...web, 'spawn_player']) {
    assert.equal(h.names(player.agent).includes(name), false, `player must not see ${name}`)
  }
  assert.equal(h.names(player.agent).includes(`${prefix}start_game`), false,
    'host lifecycle tools stay out of the player preset')

  // Another preset is not narrowed at all.
  assert.deepEqual(h.names(standard.agent), sorted([...standardSurface, 'spawn_player']))
  assert.ok(h.names(standard.agent).includes('bash'))
})

test('a tool registered after the mask becomes visible without a restart', options, async t => {
  const h = await mount(t)
  const player = await h.agent('refresh-player', 'ra2yr')
  h.policy.reconcileAll()
  const fresh = `${prefix}neutral_building_scan`
  assert.equal(h.names(player.agent).includes(fresh), false)

  // `reload_actions` re-publishes the server list into the preset scope; the
  // registry's tools/change must recompute the mask snapshot.
  h.register(h.presets.get('ra2yr').scope.ctx, fresh)
  assert.equal(h.names(player.agent).includes(fresh), true)
})

test('the host executes write and web tools; the player is refused by the guard', options, async t => {
  const h = await mount(t)
  const host = await h.agent('exec-host', 'ra2yr-host')
  const player = await h.agent('exec-player', 'ra2yr')
  h.policy.reconcileAll()

  const hostWrite = await h.execute(host.agent, 'write')
  assert.equal(hostWrite.isError, false)
  await h.execute(host.agent, 'web_search')
  await h.execute(host.agent, 'web_fetch')
  assert.deepEqual(h.executed, ['write', 'web_search', 'web_fetch'])

  for (const name of ['write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch']) {
    const before = h.executed.length
    const result = await h.execute(player.agent, name)
    assert.equal(result.isError, true, `player call to ${name} must be refused`)
    assert.match(JSON.stringify(result), /玩家模式禁止工具/)
    assert.equal(h.executed.length, before, `player call to ${name} must not reach the body`)
  }
})

test('only the host may spawn a player; own spawn registrations cannot bypass the role guard', options, async t => {
  const h = await mount(t)
  const host = await h.agent('spawn-host', 'ra2yr-host', true)
  const player = await h.agent('spawn-player', 'ra2yr', true)
  h.policy.reconcileAll()

  await h.execute(host.agent, 'spawn_player')
  assert.deepEqual(h.executed, ['spawn_player'])

  const denied = await h.execute(player.agent, 'spawn_player')
  assert.equal(denied.isError, true)
  assert.match(JSON.stringify(denied), /玩家模式禁止工具 spawn_player/)
  assert.equal(h.executed.includes('spawn_player'), true)
  assert.equal(h.executed.filter(name => name === 'spawn_player').length, 1,
    'the player spawn call never reached the body')
})

test('tools/change and a preset rebind keep each role mask stable', options, async t => {
  const h = await mount(t)
  const host = await h.agent('changing-host', 'standard', true)
  host.rebind('ra2yr-host')
  h.policy.reconcile(host.agent)
  assert.deepEqual(h.names(host.agent), hostBattle)

  // A late global tool is inherited but never admitted by the role mask.
  const late = h.register(h.ctx, 'new_untrusted_editor')
  assert.deepEqual(h.names(host.agent), hostBattle)

  // A late prefix tool is admitted while its preset remains composed.
  const extra = `${prefix}get_room_info`
  const removeLifecycle = h.register(h.presets.get('ra2yr-host').scope.ctx, extra)
  assert.deepEqual(h.names(host.agent), sorted([...hostBattle, extra]))

  // Leaving the room preset lifts the mask entirely.
  host.rebind('standard')
  h.policy.reconcile(host.agent)
  assert.ok(h.names(host.agent).includes('bash'), 'standard regains its inherited editing tools')
  assert.equal(h.names(host.agent).includes(extra), false, 'only the host preset inherits the extra tool')

  host.rebind('ra2yr-host')
  h.policy.reconcile(host.agent)
  assert.deepEqual(h.names(host.agent), sorted([...hostBattle, extra]))

  removeLifecycle()
  late()
  assert.deepEqual(h.names(host.agent), hostBattle)
})

test('a real restrict failure propagates and keeps the previous role mask', options, async t => {
  const h = await mount(t)
  const { agent } = await h.agent('failed-refresh', 'ra2yr-host', true)
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), hostBattle)

  const inherited = h.environment.inheritedToolNames
  h.environment.inheritedToolNames = target => [...inherited(target), `${prefix}not_registered`]
  assert.throws(() => h.policy.reconcile(agent), /unknown global tool.*not_registered/)
  assert.deepEqual(h.names(agent), hostBattle, 'previous mask survives an actual registry rejection')

  h.environment.inheritedToolNames = inherited
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), hostBattle)
})
