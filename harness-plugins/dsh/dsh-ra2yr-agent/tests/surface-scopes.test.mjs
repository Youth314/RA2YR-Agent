import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { test } from 'node:test'

import { SurfacePolicy } from '../lib/policy.js'
import { BATTLE_READ_TOOLS, modeToolDenial } from '../lib/learning.js'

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
  // Root and preset registrations are both inherited by Agent scopes.
  for (const name of [...retrieval, ...editing, ...unrelated, 'send_message']) {
    rootDisposers.set(name, register(ctx, name))
  }
  for (const id of ['ra2yr-host', 'ra2yr']) {
    for (const name of [...lifecycle, ...web]) register(presets.get(id).scope.ctx, name)
  }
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
    visibleToolNames: names,
    // Query the parent, not the masked Agent and not the global-only registry.
    inheritedToolNames: agent => ctx.tools.schemas(scopeParentOf(scopeOf(agent.ctx))).map(tool => tool.name),
    liveAgents: () => agents,
  }
  const policy = new SurfacePolicy(environment, { presetIds: ['ra2yr', 'ra2yr-host'], toolPrefix: prefix })
  t.after(() => policy.dispose())
  ctx.on('tools/change', () => policy.reconcileAll())
  // Same monotonic dispatch boundary used by the root plugin; no game/process bodies run.
  ctx.tools.guard(exec => {
    if (!['ra2yr', 'ra2yr-host'].includes(environment.composedPreset(exec.agent))) return undefined
    return modeToolDenial(exec.name, exec.arguments, policy.isReleased(exec.agent), prefix)
      ?? (exec.name === 'spawn_player' && environment.composedPreset(exec.agent) !== 'ra2yr-host'
        ? 'only the host may spawn players' : undefined)
  })
  let call = 0
  const execute = (agent, name) => ctx.tools.execute({
    signal: new AbortController().signal, callId: `surface-${++call}`, name, arguments: {}, agent,
  })
  return { ctx, presets, agent, names, environment, policy, register, rootDisposers, executed, execute }
}

const hostBattle = sorted([...retrieval, ...lifecycle, 'send_message', 'spawn_player'])
const playerBattle = sorted([...retrieval, ...lifecycle, ...gameplay, 'send_message'])
const review = sorted([...retrieval, ...editing, ...web, 'send_message', 'spawn_player'])

// This contract test intentionally uses the old visible-name algorithm, not a mocked throw.
test('real DSH restrict rejects Agent-owned spawn and the swallowed failure leaves inherited tools visible', options, async t => {
  const h = await mount(t)
  const { agent, rebind } = await h.agent('reproducer', 'standard', true)
  rebind('ra2yr-host')
  const inherited = h.environment.inheritedToolNames(agent)
  assert.ok(inherited.includes(lifecycle[0]), 'parent query includes preset-owned tools')
  assert.ok(inherited.includes('bash'), 'parent query includes root tools')
  assert.ok(!inherited.includes('spawn_player'), 'parent query excludes Agent-owned tools')
  assert.ok(h.names(agent).includes('spawn_player'))
  const legacyAllow = h.names(agent).filter(name => name.startsWith(prefix)
    || BATTLE_READ_TOOLS.has(name) || ['send_message', 'spawn_player'].includes(name))
  assert.throws(() => agent.ctx.tools.restrict({ allow: legacyAllow }), /unknown global tool.*spawn_player/)
  for (const name of ['bash', 'write', 'edit', 'codegraph_explore', 'codex_image_generate']) {
    assert.ok(h.names(agent).includes(name), `failed restriction leaks ${name}`)
  }
  // The same real restriction succeeds when given the inherited-only name source.
  const dispose = agent.ctx.tools.restrict({ allow: inherited.filter(name => legacyAllow.includes(name)) })
  assert.deepEqual(h.names(agent), hostBattle)
  dispose()
})

test('standard to host masks inherited tools while preserving own spawn; player remains unchanged', options, async t => {
  const h = await mount(t)
  const host = await h.agent('switch-host', 'standard', true)
  const player = await h.agent('player', 'ra2yr')
  assert.ok(h.names(host.agent).includes('bash'))
  host.rebind('ra2yr-host')
  h.policy.reconcile(host.agent)
  h.policy.reconcile(player.agent)
  assert.deepEqual(h.names(host.agent), hostBattle)
  assert.deepEqual(h.names(player.agent), playerBattle)
  await h.execute(host.agent, 'spawn_player')
  assert.deepEqual(h.executed, ['spawn_player'])
})

test('review removes inherited game tools and denies own spawn execution even though its schema remains', options, async t => {
  const h = await mount(t)
  const { agent } = await h.agent('review-player', 'ra2yr', true)
  const withOwn = sorted([...playerBattle, 'spawn_player'])
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), withOwn)
  h.policy.release(agent)
  assert.equal(h.policy.isReleased(agent), true)
  // restrict() cannot hide own registrations: presentation and dispatch are distinct assertions.
  assert.deepEqual(h.names(agent), review)
  const result = await h.execute(agent, 'spawn_player')
  assert.equal(h.executed.includes('spawn_player'), false)
  assert.match(JSON.stringify(result), /复盘模式禁止工具/)
  for (const name of lifecycle) {
    await h.execute(agent, name)
    assert.equal(h.executed.includes(name), false)
  }
  h.policy.restore(agent)
  assert.equal(h.policy.isReleased(agent), false)
  assert.deepEqual(h.names(agent), withOwn)
  await h.execute(agent, 'spawn_player')
  assert.equal(h.executed.includes('spawn_player'), false, 'a player still may not spawn in battle')
  await h.execute(agent, lifecycle[0])
  assert.deepEqual(h.executed, [lifecycle[0]])
})

test('tools/change, review restore and preset rebind never re-expose inherited editing tools in battle', options, async t => {
  const h = await mount(t)
  const host = await h.agent('changing-host', 'standard', true)
  host.rebind('ra2yr-host')
  h.policy.reconcile(host.agent)
  assert.deepEqual(h.names(host.agent), hostBattle)
  const late = h.register(h.ctx, 'new_untrusted_editor')
  assert.deepEqual(h.names(host.agent), hostBattle)
  const extraLifecycle = `${prefix}get_room_info`
  const removeLifecycle = h.register(h.presets.get('ra2yr-host').scope.ctx, extraLifecycle)
  assert.deepEqual(h.names(host.agent), sorted([...hostBattle, extraLifecycle]))
  h.policy.release(host.agent)
  h.register(h.ctx, 'another_untrusted_editor')
  assert.deepEqual(h.names(host.agent), review)
  h.policy.restore(host.agent)
  assert.deepEqual(h.names(host.agent), sorted([...hostBattle, extraLifecycle]))
  removeLifecycle()
  late()
  assert.deepEqual(h.names(host.agent), hostBattle)
  host.rebind('standard')
  h.policy.reconcile(host.agent)
  assert.ok(h.names(host.agent).includes('bash'), 'leaving the game preset restores standard capabilities')
  host.rebind('ra2yr-host')
  h.policy.reconcile(host.agent)
  assert.deepEqual(h.names(host.agent), hostBattle)
})

test('the player exposes and executes search/fetch only in review, then revokes them on restore', options, async t => {
  const h = await mount(t)
  const { agent } = await h.agent('web-ra2yr', 'ra2yr')
  h.policy.reconcile(agent)
  for (const name of web) {
    assert.ok(!h.names(agent).includes(name))
    const before = h.executed.length
    await h.execute(agent, name)
    assert.equal(h.executed.length, before, 'battle cannot execute even an explicit web call')
    assert.ok(modeToolDenial(name, {}, false, prefix), 'own web registrations are also denied in battle')
  }
  h.policy.release(agent)
  for (const name of web) {
    assert.ok(h.names(agent).includes(name))
    const before = h.executed.length
    await h.execute(agent, name)
    assert.equal(h.executed.length, before + 1)
    assert.equal(h.executed.at(-1), name)
  }
  h.policy.restore(agent)
  for (const name of web) assert.ok(!h.names(agent).includes(name))
  // The host never enters review, so its battle mask keeps web tools hidden too.
  const host = await h.agent('web-host', 'ra2yr-host', true)
  h.policy.reconcile(host.agent)
  for (const name of web) assert.ok(!h.names(host.agent).includes(name))
})

// Supply a stale registry snapshot, but let the real ToolRuntime reject it.
// No replaceable stub of tools.restrict participates in these failure cases.
test('real restrict failure propagates without removing a previous battle mask', options, async t => {
  const h = await mount(t)
  const { agent } = await h.agent('failed-refresh', 'ra2yr-host', true)
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), hostBattle)
  const inherited = h.environment.inheritedToolNames
  h.environment.inheritedToolNames = agent => [...inherited(agent), `${prefix}not_registered`]
  assert.throws(() => h.policy.reconcile(agent), /unknown global tool.*not_registered/)
  assert.deepEqual(h.names(agent), hostBattle, 'previous mask survives an actual registry rejection')
  assert.equal(h.policy.isReleased(agent), false)
  h.environment.inheritedToolNames = inherited
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), hostBattle)
})

test('real restrict failure on first reconciliation is surfaced rather than swallowed', options, async t => {
  const h = await mount(t)
  const { agent, rebind } = await h.agent('failed-first-mask', 'standard', true)
  rebind('ra2yr-host')
  const inherited = h.environment.inheritedToolNames
  h.environment.inheritedToolNames = agent => [...inherited(agent), `${prefix}not_registered`]
  assert.throws(() => h.policy.reconcile(agent), /unknown global tool.*not_registered/)
  assert.equal(h.policy.isReleased(agent), false)
  h.environment.inheritedToolNames = inherited
  h.policy.reconcile(agent)
  assert.deepEqual(h.names(agent), hostBattle)
})

test('review transition rejection keeps the battle mask and mode until a successful retry', options, async t => {
  const h = await mount(t)
  const { agent } = await h.agent('failed-review', 'ra2yr-host', true)
  h.policy.reconcile(agent)
  // Simulate a snapshot that raced unregistration of an otherwise allowed review tool.
  h.rootDisposers.get('skill')()
  const inherited = h.environment.inheritedToolNames
  h.environment.inheritedToolNames = agent => [...inherited(agent), 'skill']
  assert.throws(() => h.policy.release(agent), /unknown global tool.*skill/)
  assert.equal(h.policy.isReleased(agent), false)
  assert.deepEqual(h.names(agent), hostBattle)
  h.environment.inheritedToolNames = inherited
  h.policy.release(agent)
  assert.equal(h.policy.isReleased(agent), true)
  assert.deepEqual(h.names(agent), review.filter(name => name !== 'skill'))
  h.environment.inheritedToolNames = agent => [...inherited(agent), `${prefix}not_registered`]
  assert.throws(() => h.policy.restore(agent), /unknown global tool.*not_registered/)
  assert.equal(h.policy.isReleased(agent), true, 'failed restore retains review mode')
  assert.deepEqual(h.names(agent), review.filter(name => name !== 'skill'))
  h.environment.inheritedToolNames = inherited
  h.policy.restore(agent)
  assert.deepEqual(h.names(agent), hostBattle)
})
