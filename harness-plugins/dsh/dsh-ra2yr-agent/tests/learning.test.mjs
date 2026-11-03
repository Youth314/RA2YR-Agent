import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import { learningWorkspace, modeToolDenial, REVIEW_TOOLS } from '../lib/learning.js'
import { selectTools } from '../lib/tool-selection.js'

// Unit tests use the exact public service shape, without booting any Host.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/dsh-sandbox-policy'
    ? `export class SandboxPolicyService {
        static inject = ['sessionProjections'];
        constructor(ctx, config) { this.ctx = ctx; this.defaultMode = config.mode; this.workspaceRoot = config.workspaceRoot }
        resolve(request = {}) { return { mode: request.mode ?? request.session?.override ?? this.defaultMode,
          workspaceRoot: request.session?.header.cwd ?? this.workspaceRoot,
          ...(request.session ? { sessionId: request.session.id } : {}) } }
      }`
    : specifier === '@deepseek-ai/dsh-scope'
      ? 'export const scopeOf = ctx => ctx.scope; export const scopeParentOf = scope => scope.parent;'
    : specifier === '@deepseek-ai/cordis'
      ? 'export const resolveConfig = (runtime, value) => value;'
    : specifier === 'zod'
      ? `const schema = new Proxy({ parse: value => value }, { get: (target, key) => key in target ? target[key] : () => schema });
         export const z = { enum: () => schema, object: () => schema, boolean: () => schema };`
    : specifier === '@deepseek-ai/dsh-session'
      ? `export const SessionSeq = value => value;
         export const pluginRecordOf = event => event.ignorable === true && event.type.startsWith('plugin:') ? event : undefined;
         export function appendPluginRecord(session, type, data) {
           const records = session.records ??= [];
           const seq = records.length;
           records.push({ type, data: structuredClone(data), seq, time: Date.now(), ignorable: true });
           return seq;
         }`
    : specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : specifier === '@deepseek-ai/dsh-llm'
        ? 'export const createUserMessage = value => value;' : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { LearningSandboxPolicy } = await import('../lib/learning-policy.js')
const { apply } = await import('../lib/index.js')
const { modeProjectionDefinition, recordAppliedMode } = await import('../lib/mode-state.js')
hooks.deregister()

function projectionMock() {
  let definition = modeProjectionDefinition
  return {
    register(value) { definition = value },
    stateOf(session, key) {
      if (key === 'agentPreset') return session.preset
      if (key !== 'ra2yrMode') return undefined
      return (session.records ?? []).reduce((state, event) => definition.apply(state, event), definition.init())
    },
    wire(session) { return definition.wire.view(this.stateOf(session, 'ra2yrMode')) },
  }
}

function fixture(t) {
  const home = mkdtempSync(join(tmpdir(), 'ra2yr-learning-unit-'))
  t.after(() => {
    assert.equal(dirname(home), tmpdir())
    assert.ok(home.startsWith(join(tmpdir(), 'ra2yr-learning-unit-')))
    rmSync(home, { recursive: true, force: true })
  })
  const root = join(home, 'learning')
  mkdirSync(root)
  for (const name of ['.git', 'actions', 'knowledge', 'tests']) mkdirSync(join(root, name))
  writeFileSync(join(root, '.ra2yr-learning.json'), '{"schema":1}\n')
  const previous = process.env.RA2YR_AGENT_HOME
  process.env.RA2YR_AGENT_HOME = home
  t.after(() => { if (previous === undefined) delete process.env.RA2YR_AGENT_HOME; else process.env.RA2YR_AGENT_HOME = previous })
  return { home, root }
}

test('workspace requires explicit native HOME, initialized marker and real directories without creating anything', t => {
  const { home, root } = fixture(t)
  assert.equal(learningWorkspace().root, root)
  assert.match(learningWorkspace({}).error, /初始化/)
  assert.match(learningWorkspace({ RA2YR_AGENT_HOME: 'relative' }).error, /不可用/)
  const absent = join(home, 'absent')
  assert.ok(learningWorkspace({ RA2YR_AGENT_HOME: absent }).error)
  assert.equal(existsSync(absent), false)
  const alias = join(home, 'alias')
  symlinkSync(root, alias, 'dir')
  assert.ok(learningWorkspace({ RA2YR_AGENT_HOME: alias }).error)
  writeFileSync(join(root, '.ra2yr-learning.json'), '{"schema":2}')
  assert.ok(learningWorkspace().error)
})

test('extension selection unions tagged MCP metadata with static names; hosts remain static', () => {
  const available = [{ name: 'produce' }, { name: 'start_game' },
    { name: 'extension', _meta: { ra2yr_extension: true } },
    { name: 'false_tag', _meta: { ra2yr_extension: 'true' } }, { name: 'plain' }]
  assert.deepEqual(selectTools(available, ['produce'], true).map(t => t.name), ['produce', 'extension'])
  assert.deepEqual(selectTools(available, ['start_game'], false).map(t => t.name), ['start_game'])
  assert.deepEqual(selectTools(available, [], false), available)
  assert.deepEqual(selectTools(available, ['extension'], true).map(t => t.name), ['extension'])
})

test('explicit battle/review allowlists deny own tools, all game calls in review and escalation', () => {
  for (const name of ['read', 'read_image', 'glob', 'grep', 'send_message', 'mcp__ra2yr__produce']) {
    assert.equal(modeToolDenial(name, {}, false, 'mcp__ra2yr__'), undefined)
  }
  for (const name of ['write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch', 'spawn_teammate', 'own_unsafe_tool']) {
    assert.ok(modeToolDenial(name, {}, false, 'mcp__ra2yr__'))
  }
  for (const name of REVIEW_TOOLS) assert.equal(modeToolDenial(name, {}, true, 'mcp__ra2yr__'), undefined)
  for (const name of ['mcp__ra2yr__produce', 'mcp__ra2yr__extension', 'spawn_player', 'own_unsafe_tool']) {
    assert.ok(modeToolDenial(name, {}, true, 'mcp__ra2yr__'))
  }
  for (const sandbox_permissions of ['workspace-write', 'danger-full-access', undefined]) {
    assert.ok(modeToolDenial('bash', { sandbox_permissions }, true, 'mcp__ra2yr__'))
  }
})

test('policy resolves persisted presets independently of immutable header cwd and caps every override', t => {
  const { root } = fixture(t)
  const ctx = { sessionProjections: projectionMock() }
  const service = new LearningSandboxPolicy(ctx, { mode: 'workspace-write', workspaceRoot: '/deployment' })
  for (const preset of ['ra2yr', 'ra2yr-host']) {
    const session = { id: preset, preset, header: Object.freeze({ cwd: '/main-project', agentPreset: 'old-preset' }) }
    assert.deepEqual(service.resolve({ session }), { mode: 'read-only', workspaceRoot: root, sessionId: preset })
    recordAppliedMode(session, 'review')
    assert.equal(service.resolve({ session }).mode, 'workspace-write')
    assert.equal(service.resolve({ session, mode: 'danger-full-access' }).mode, 'workspace-write')
    session.override = 'read-only'
    assert.equal(service.resolve({ session }).mode, 'read-only')
    assert.equal(service.resolve({ session, mode: 'danger-full-access' }).mode, 'read-only')
    assert.equal(session.header.cwd, '/main-project')
    delete session.override
    delete process.env.RA2YR_AGENT_HOME
    assert.equal(service.resolve({ session }).mode, 'read-only')
    process.env.RA2YR_AGENT_HOME = root + '/..' // dot-dot HOME is invalid too
    assert.equal(service.resolve({ session }).mode, 'read-only')
    process.env.RA2YR_AGENT_HOME = root.slice(0, -'/learning'.length)
    recordAppliedMode(session, 'battle')
    assert.equal(service.resolve({ session }).mode, 'read-only')
  }
  const other = { id: 'other', preset: 'standard', header: { cwd: '/other' } }
  assert.deepEqual(service.resolve({ session: other, mode: 'danger-full-access' }),
    { mode: 'danger-full-access', workspaceRoot: '/other', sessionId: 'other' })
  assert.deepEqual(service.resolve(), { mode: 'workspace-write', workspaceRoot: '/deployment' })
})

test('root adapter prepends effective cwd before baseline and guards Agent-owned tools without a Host', async t => {
  const { root } = fixture(t)
  const events = [], contexts = [], calls = [], routes = new Map()
  let guard, current = '/main-project', rejectMask = false
  const inherited = ['read', 'bash', 'mcp__ra2yr__produce']
  const session = { id: 'live', preset: 'custom-player', header: Object.freeze({ cwd: current }), records: [] }
  const hostSession = { id: 'host', preset: 'custom-host', header: { cwd: '/main-project' }, records: [] }
  const liveAgents = []
  const makeAgent = () => {
    const created = { preset: session.preset, session,
      ctx: { scope: { parent: { id: 'preset-scope' } }, tools: { restrict: () => {
        if (rejectMask) throw new Error('mask unavailable')
        return () => {}
      } } }, inject: () => {}, status: 'idle' }
    liveAgents.push(created)
    return created
  }
  let agent = makeAgent()
  let flushes = 0
  const projections = projectionMock()
  const ctx = {
    on: (name, callback, options) => { events.push({ name, callback, options }) },
    inject: (_services, callback) => callback(ctx), effect: callback => { callback() },
    logger: { info() {}, warn() {} }, agents: { list: () => [agent] },
    tools: { schemas: scope => {
      assert.ok(scope?.id === 'preset-scope' || scope?.id === 'host-scope',
        'mask must read an Agent parent scope, not own or root-only tools')
      return inherited.map(name => ({ name }))
    }, guard: callback => { guard = callback } },
    workingDirectory: { get: () => current, set: async (_agent, path) => { calls.push('set'); current = path } },
    systemPrompt: { context: value => contexts.push(value) },
    connection: { fetch: { register: route => { routes.set(route.path, route.fetch); return () => {} } } },
    sessionProjections: projections,
    sessions: { get: id => [session, hostSession].find(candidate => candidate.id === id), flush: async value => {
      assert.ok([session, hostSession].includes(value)); flushes++; return true
    } },
    sessionPersistence: { open() { throw new Error('live unit session must not enter the cold path') } },
    sessionQuery: { observeSession: async id => {
      const target = [session, hostSession].find(candidate => candidate.id === id)
      assert.ok(target)
      return { projections: { values: { agentPreset: target.preset, ra2yrMode: projections.wire(target) } },
        [Symbol.dispose]() {} }
    } },
    get: name => name === 'agentPresets' ? { composedPreset: value => liveAgents.find(candidate => candidate.ctx === value)?.preset }
      : name === 'fs' || name === 'shell' ? { sandboxMode: 'workspace-write' } : undefined,
  }
  ctx.sandboxPolicy = new LearningSandboxPolicy(ctx, { mode: 'danger-full-access', workspaceRoot: '/deployment' })
  apply(ctx, { presetId: 'custom-player', hostPresetId: 'custom-host', toolPrefix: 'mcp__ra2yr__',
    keepSections: [], dropSources: [], denyInHost: [], repoRoot: '' })
  const prepended = events.find(event => event.name === 'agent/pre-step' && event.options?.prepend)
  assert.ok(prepended)
  await prepended.callback({ agent }, async () => { calls.push('baseline'); assert.equal(current, root); return { kind: 'enter', messages: [] } })
  assert.deepEqual(calls, ['set', 'baseline'])
  assert.equal(agent.session.header.cwd, '/main-project')
  assert.deepEqual(ctx.sandboxPolicy.resolve({ session: agent.session }),
    { mode: 'read-only', workspaceRoot: root, sessionId: 'live' })
  assert.equal(guard({ agent, name: 'read', arguments: {} }), undefined)
  assert.ok(guard({ agent, name: 'own_unsafe_tool', arguments: {} }))
  const mode = await routes.get('/api/ra2yr-mode/grant')(new Request('http://unit.invalid', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'test', method: 'ra2yr-mode/grant', payload: { sessionId: 'live', review: true } }),
  }))
  const selected = (await mode.json()).result.value
  assert.equal(selected.selected, 'review')
  assert.equal(selected.applied, 'battle')
  assert.equal(selected.pending, true)
  assert.ok(guard({ agent, name: 'write', arguments: {} }), 'selected mode must not alter applied dispatch yet')
  assert.equal(ctx.sandboxPolicy.resolve({ session }).mode, 'read-only')
  const enteredReview = await prepended.callback({ agent }, async () => ({ kind: 'enter', messages: [] }))
  assert.equal(projections.wire(session).applied, 'review')
  assert.equal(projections.wire(session).pending, false)
  assert.equal(enteredReview.messages.at(-1).source.mode, 'review')
  assert.ok(flushes >= 3, 'selection and each accepted boundary must flush native records')
  assert.ok(session.records.every(record => record.ignorable === true && record.type.startsWith('plugin:ra2yr-mode/')))
  assert.deepEqual(ctx.sandboxPolicy.resolve({ session: agent.session, mode: 'danger-full-access' }),
    { mode: 'workspace-write', workspaceRoot: root, sessionId: 'live' })
  assert.equal(ctx.sandboxPolicy.resolve({ session: hostSession, mode: 'danger-full-access' }).mode, 'read-only')
  assert.equal(ctx.sandboxPolicy.resolve({ session: hostSession }).workspaceRoot, root)
  // The host manages matches only: review selection is refused without writing.
  const hostAgent = { preset: 'custom-host', session: hostSession,
    ctx: { scope: { parent: { id: 'host-scope' } }, tools: { restrict: () => () => {} } }, inject() {}, status: 'idle' }
  liveAgents.push(hostAgent)
  const hostGrant = await routes.get('/api/ra2yr-mode/grant')(new Request('http://unit.invalid', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'host', method: 'ra2yr-mode/grant', payload: { sessionId: 'host', review: true } }),
  }))
  const hostReply = (await hostGrant.json()).result
  assert.equal(hostReply.ok, false)
  assert.equal(hostReply.error.code, 'ra2yr-mode/role')
  assert.deepEqual(hostSession.records, [])
  // A stale review record from an earlier build cannot grant host editing tools.
  hostSession.records.push(
    { type: 'plugin:ra2yr-mode/selected', data: { mode: 'review' }, seq: 0, time: 0, ignorable: true },
    { type: 'plugin:ra2yr-mode/applied', data: { mode: 'review' }, seq: 1, time: 0, ignorable: true })
  await prepended.callback({ agent: hostAgent }, async () => ({ kind: 'enter', messages: [] }))
  assert.equal(projections.wire(hostSession).applied, 'battle')
  assert.equal(projections.wire(hostSession).selected, 'review', 'the stale intent stays visible but is not applied')
  assert.equal(guard({ agent, name: 'write', arguments: {} }), undefined)
  assert.ok(guard({ agent, name: 'mcp__ra2yr__produce', arguments: {} }))
  assert.ok(guard({ agent, name: 'bash', arguments: { sandbox_permissions: 'danger-full-access' } }))
  const oldAgent = agent
  for (const event of events.filter(event => event.name === 'agent/disposed')) event.callback({ agent: oldAgent })
  const recordsBeforeRebuild = session.records.length
  agent = makeAgent()
  assert.notEqual(agent, oldAgent)
  for (const event of events.filter(event => event.name === 'agent/created')) event.callback({ agent })
  await prepended.callback({ agent }, async () => ({ kind: 'enter', messages: [] }))
  assert.equal(session.records.length, recordsBeforeRebuild, 'rebuilding an Agent does not reset or duplicate applied mode')
  assert.equal(guard({ agent, name: 'write', arguments: {} }), undefined)
  assert.equal(ctx.sandboxPolicy.resolve({ session }).mode, 'workspace-write')
  inherited.push('skill')
  rejectMask = true
  let entered = false
  await assert.rejects(prepended.callback({ agent }, async () => { entered = true; return { kind: 'enter', messages: [] } }), /mask unavailable/)
  assert.equal(entered, false, 'failed restriction must prevent the next model request')
  rejectMask = false
  await prepended.callback({ agent }, async () => ({ kind: 'enter', messages: [] }))
  agent.preset = agent.session.preset = 'standard'
  await prepended.callback({ agent }, async () => ({ kind: 'enter', messages: [] }))
  agent.preset = agent.session.preset = 'custom-player'
  await prepended.callback({ agent }, async () => ({ kind: 'enter', messages: [] }))
  assert.equal(ctx.sandboxPolicy.resolve({ session: agent.session }).mode, 'workspace-write', 'rebind must preserve the same Session review intent')
  assert.equal(projections.wire(session).selected, 'review')
  assert.equal(projections.wire(session).applied, 'review')
  ctx.get = name => name === 'agentPresets' ? { composedPreset: value => liveAgents.find(candidate => candidate.ctx === value)?.preset } : undefined
  assert.match(guard({ agent, name: 'write', arguments: {} }), /enforcement/)
  assert.match(guard({ agent, name: 'bash', arguments: {} }), /enforcement/)
  delete process.env.RA2YR_AGENT_HOME
  assert.match(guard({ agent, name: 'read', arguments: {} }), /初始化/)
  assert.match(contexts[0].text({ agent }), /初始化/)
})
