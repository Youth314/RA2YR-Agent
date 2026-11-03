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
    : specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : specifier === '@deepseek-ai/dsh-llm'
        ? 'export const createUserMessage = value => value;' : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { LearningSandboxPolicy } = await import('../lib/learning-policy.js')
const { apply } = await import('../lib/index.js')
hooks.deregister()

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
  const ctx = { sessionProjections: { stateOf: session => session.preset } }
  const service = new LearningSandboxPolicy(ctx, { mode: 'workspace-write', workspaceRoot: '/deployment' })
  for (const preset of ['ra2yr', 'ra2yr-host']) {
    const session = { id: preset, preset, header: Object.freeze({ cwd: '/main-project', agentPreset: 'old-preset' }) }
    assert.deepEqual(service.resolve({ session }), { mode: 'read-only', workspaceRoot: root, sessionId: preset })
    service.setReview(session, true)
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
    service.setReview(session, false)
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
  const agent = { preset: 'custom-player', session: { id: 'live', preset: 'custom-player', header: Object.freeze({ cwd: current }) },
    ctx: { scope: { parent: { id: 'preset-scope' } }, tools: { restrict: () => {
      if (rejectMask) throw new Error('mask unavailable')
      return () => {}
    } } }, inject: () => {}, status: 'idle' }
  const ctx = {
    on: (name, callback, options) => { events.push({ name, callback, options }) },
    inject: (_services, callback) => callback(ctx), effect: callback => { callback() },
    logger: { info() {}, warn() {} }, agents: { list: () => [agent] },
    tools: { schemas: scope => {
      assert.equal(scope, agent.ctx.scope.parent, 'mask must read the parent, not own or root-only tools')
      return inherited.map(name => ({ name }))
    }, guard: callback => { guard = callback } },
    workingDirectory: { get: () => current, set: async (_agent, path) => { calls.push('set'); current = path } },
    systemPrompt: { context: value => contexts.push(value) },
    connection: { fetch: { register: route => { routes.set(route.path, route.fetch); return () => {} } } },
    sessionProjections: { stateOf: session => session.preset },
    get: name => name === 'agentPresets' ? { composedPreset: () => agent.preset }
      : name === 'fs' || name === 'shell' ? { sandboxMode: 'workspace-write' } : undefined,
  }
  ctx.sandboxPolicy = new LearningSandboxPolicy(ctx, { mode: 'danger-full-access', workspaceRoot: '/deployment' })
  apply(ctx, { presetId: 'custom-player', hostPresetId: 'custom-host', toolPrefix: 'mcp__ra2yr__',
    keepSections: [], dropSources: [], denyInHost: [], repoRoot: '' })
  const prepended = events.find(event => event.name === 'agent/pre-step' && event.options?.prepend)
  assert.ok(prepended)
  await prepended.callback({ agent }, async () => { calls.push('baseline'); assert.equal(current, root); return { kind: 'enter' } })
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
  assert.equal((await mode.json()).result.value.review, true)
  assert.deepEqual(ctx.sandboxPolicy.resolve({ session: agent.session, mode: 'danger-full-access' }),
    { mode: 'workspace-write', workspaceRoot: root, sessionId: 'live' })
  const hostSession = { id: 'host', preset: 'custom-host', header: { cwd: '/main-project' } }
  assert.equal(ctx.sandboxPolicy.resolve({ session: hostSession, mode: 'danger-full-access' }).mode, 'read-only')
  assert.equal(ctx.sandboxPolicy.resolve({ session: hostSession }).workspaceRoot, root)
  assert.equal(guard({ agent, name: 'write', arguments: {} }), undefined)
  assert.ok(guard({ agent, name: 'mcp__ra2yr__produce', arguments: {} }))
  assert.ok(guard({ agent, name: 'bash', arguments: { sandbox_permissions: 'danger-full-access' } }))
  inherited.push('skill')
  rejectMask = true
  let entered = false
  await assert.rejects(prepended.callback({ agent }, async () => { entered = true; return { kind: 'enter' } }), /mask unavailable/)
  assert.equal(entered, false, 'failed restriction must prevent the next model request')
  rejectMask = false
  await prepended.callback({ agent }, async () => ({ kind: 'enter' }))
  agent.preset = agent.session.preset = 'standard'
  await prepended.callback({ agent }, async () => ({ kind: 'enter' }))
  agent.preset = agent.session.preset = 'custom-player'
  await prepended.callback({ agent }, async () => ({ kind: 'enter' }))
  assert.equal(ctx.sandboxPolicy.resolve({ session: agent.session }).mode, 'read-only', 'rebind cannot retain stale review permission')
  // Return to review for the enforcement-unavailable guard checks below.
  await routes.get('/api/ra2yr-mode/grant')(new Request('http://unit.invalid', {
    method: 'POST', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'test', method: 'ra2yr-mode/grant', payload: { sessionId: 'live', review: true } }),
  }))
  ctx.get = name => name === 'agentPresets' ? { composedPreset: () => agent.preset } : undefined
  assert.match(guard({ agent, name: 'write', arguments: {} }), /enforcement/)
  assert.match(guard({ agent, name: 'bash', arguments: {} }), /enforcement/)
  delete process.env.RA2YR_AGENT_HOME
  assert.match(guard({ agent, name: 'read', arguments: {} }), /初始化/)
  assert.match(contexts[0].text({ agent }), /初始化/)
})
