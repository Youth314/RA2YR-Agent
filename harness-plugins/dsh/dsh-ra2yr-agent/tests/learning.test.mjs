import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { registerHooks } from 'node:module'
import { test } from 'node:test'
import {
  HOST_MAINTENANCE_TOOLS, PLAYER_READ_TOOLS, learningWorkspace, roleToolDenial,
} from '../lib/learning.js'
import { selectTools } from '../lib/tool-selection.js'

// Unit tests use the exact public service shape, without booting any Host.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/dsh-sandbox-policy'
    ? `export class SandboxPolicyService {
        static inject = ['sessionProjections'];
        constructor(ctx, config) { this.ctx = ctx; this.defaultMode = config.mode; this.workspaceRoot = config.workspaceRoot }
        resolve(request = {}) {
          const { session } = request
          return { mode: request.mode ?? (session === undefined ? undefined
              : this.ctx.sessionProjections.stateOf(session, 'sandboxMode')) ?? this.defaultMode,
            workspaceRoot: session?.header?.cwd ?? this.workspaceRoot,
            ...(session === undefined ? {} : { sessionId: session.id }) }
        }
      }`
    : specifier === '@deepseek-ai/dsh-scope'
      ? 'export const scopeOf = ctx => ctx.scope; export const scopeParentOf = scope => scope.parent;'
    : specifier === '@deepseek-ai/cordis'
      ? 'export const resolveConfig = (runtime, value) => value;'
    : specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { LearningSandboxPolicy } = await import('../lib/learning-policy.js')
const { apply } = await import('../lib/index.js')
hooks.deregister()

/** Session projection reads: the preset names the role, the log holds mode overrides. */
function projectionMock() {
  return {
    register() {},
    stateOf(session, key) {
      if (key === 'agentPreset') return session.preset
      if (key === 'sandboxMode') return session.sandboxMode ?? null
      return undefined
    },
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
  const available = [{ name: 'produce' }, { name: 'start_match' },
    { name: 'extension', _meta: { ra2yr_extension: true } },
    { name: 'false_tag', _meta: { ra2yr_extension: 'true' } }, { name: 'plain' }]
  assert.deepEqual(selectTools(available, ['produce'], true).map(t => t.name), ['produce', 'extension'])
  assert.deepEqual(selectTools(available, ['start_match'], false).map(t => t.name), ['start_match'])
  assert.deepEqual(selectTools(available, [], false), available)
  assert.deepEqual(selectTools(available, ['extension'], true).map(t => t.name), ['extension'])
})

test('roleToolDenial permits each role its standing tools and refuses privilege escalation', () => {
  const prefix = 'mcp__ra2yr__'
  for (const name of [...PLAYER_READ_TOOLS, 'send_message', `${prefix}produce`]) {
    assert.equal(roleToolDenial(name, {}, 'player', prefix), undefined)
  }
  for (const name of ['write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch',
    'spawn_player', 'spawn_teammate', 'own_unsafe_tool']) {
    assert.match(roleToolDenial(name, {}, 'player', prefix), /玩家模式禁止工具/)
  }
  for (const name of [...HOST_MAINTENANCE_TOOLS, 'send_message', 'spawn_player', `${prefix}start_match`]) {
    assert.equal(roleToolDenial(name, {}, 'host', prefix), undefined)
  }
  for (const name of ['spawn_teammate', 'interrupt_agent', 'own_unsafe_tool']) {
    assert.match(roleToolDenial(name, {}, 'host', prefix), /主持模式禁止工具/)
  }
  // Escalation arguments are refused before the role allow list, for every role.
  for (const role of ['player', 'host']) {
    for (const args of [{ sandbox_permissions: 'workspace-write' },
      { sandbox_permissions: 'danger-full-access' }, { justification: 'trust me' }]) {
      assert.match(roleToolDenial('read', args, role, prefix), /权限升级/)
    }
  }
  assert.equal(roleToolDenial('read', null, 'player', prefix), undefined)
})

test('sandbox policy resolves player read-only, caps the host at workspace-write and preserves explicit limits', t => {
  const { root } = fixture(t)
  const service = new LearningSandboxPolicy({ sessionProjections: projectionMock() },
    { mode: 'danger-full-access', workspaceRoot: '/deployment' })
  const player = { id: 'player', preset: 'ra2yr', header: Object.freeze({ cwd: '/main-project' }) }
  const host = { id: 'host', preset: 'ra2yr-host', header: Object.freeze({ cwd: '/main-project' }) }

  assert.deepEqual(service.resolve({ session: player }),
    { mode: 'read-only', workspaceRoot: root, sessionId: 'player' })
  assert.equal(service.resolve({ session: player, mode: 'danger-full-access' }).mode, 'read-only')
  assert.deepEqual(service.resolve({ session: host }),
    { mode: 'workspace-write', workspaceRoot: root, sessionId: 'host' })
  // An approved danger request widens neither role beyond the learning root.
  assert.equal(service.resolve({ session: host, mode: 'danger-full-access' }).mode, 'workspace-write')
  assert.equal(service.resolve({ session: host, mode: 'read-only' }).mode, 'read-only')
  // A persisted standing override stays effective.
  host.sandboxMode = 'read-only'
  assert.equal(service.resolve({ session: host }).mode, 'read-only')
  delete host.sandboxMode
  assert.equal(service.resolve({ session: host }).mode, 'workspace-write')
  // An immutable header cwd never becomes the boundary.
  assert.equal(host.header.cwd, '/main-project')

  // A deployment whose base is read-only never grants the host a write.
  const readOnly = new LearningSandboxPolicy({ sessionProjections: projectionMock() },
    { mode: 'read-only', workspaceRoot: '/deployment' })
  assert.equal(readOnly.resolve({ session: host }).mode, 'read-only')
  assert.equal(readOnly.resolve({ session: host, mode: 'danger-full-access' }).mode, 'read-only')

  // Missing or invalid HOME keeps both roles read-only and claims no learning root.
  delete process.env.RA2YR_AGENT_HOME
  assert.equal(service.resolve({ session: host }).mode, 'read-only')
  assert.equal(service.resolve({ session: host }).workspaceRoot, '/main-project')
  assert.equal(service.resolve({ session: player }).mode, 'read-only')
  process.env.RA2YR_AGENT_HOME = root + '/..'
  assert.equal(service.resolve({ session: host }).mode, 'read-only')
  process.env.RA2YR_AGENT_HOME = root.slice(0, -'/learning'.length)

  // Other presets keep the base policy unchanged, including explicit overrides.
  const other = { id: 'other', preset: 'standard', header: { cwd: '/other' } }
  assert.deepEqual(service.resolve({ session: other, mode: 'danger-full-access' }),
    { mode: 'danger-full-access', workspaceRoot: '/other', sessionId: 'other' })
  assert.deepEqual(service.resolve(), { mode: 'danger-full-access', workspaceRoot: '/deployment' })

  // Rebinding services reads the same role ids in place.
  service.setRoleIds('custom-player', 'custom-host')
  const ra2yrPlayer = { id: 'old', preset: 'ra2yr', header: { cwd: '/main-project' } }
  assert.equal(service.resolve({ session: ra2yrPlayer }).mode, 'danger-full-access')
  const customHost = { id: 'custom', preset: 'custom-host', header: { cwd: '/main-project' } }
  assert.equal(service.resolve({ session: customHost }).mode, 'workspace-write')
  const customPlayer = { id: 'custom-player', preset: 'custom-player', header: { cwd: '/main-project' } }
  assert.equal(service.resolve({ session: customPlayer }).mode, 'read-only')
})

test('root adapter sets the learning cwd before baseline and guards each role without a Host', async t => {
  const { root } = fixture(t)
  const events = [], contexts = [], routes = new Map()
  let guard, enforcement = true
  const setCalls = []
  const playerSession = { id: 'live', preset: 'custom-player', header: Object.freeze({ cwd: '/main-project' }) }
  const hostSession = { id: 'host', preset: 'custom-host', header: Object.freeze({ cwd: '/main-project' }) }
  const cwds = new Map([[playerSession.id, '/main-project'], [hostSession.id, '/main-project']])
  const liveAgents = []
  const presetOf = new Map()
  const makeAgent = (session, preset) => {
    const agent = { preset, session,
      ctx: { scope: { parent: { id: `${preset}scope` } }, tools: { restrict: () => () => {} } },
      inject() {}, status: 'idle' }
    presetOf.set(agent.ctx, preset)
    liveAgents.push(agent)
    return agent
  }
  let playerAgent = makeAgent(playerSession, 'custom-player')
  const hostAgent = makeAgent(hostSession, 'custom-host')
  const inherited = ['read', 'bash', 'mcp__ra2yr__produce']
  const ctx = {
    on: (name, callback, options) => { events.push({ name, callback, options }) },
    inject: (_services, callback) => callback(ctx), effect: callback => { callback() },
    logger: { info() {}, warn() {} }, agents: { list: () => liveAgents },
    tools: {
      schemas: scope => {
        assert.match(scope?.id ?? '', /scope$/, 'mask must read an Agent parent scope')
        return inherited.map(name => ({ name }))
      },
      guard: callback => { guard = callback; return () => {} },
    },
    workingDirectory: {
      get: session => cwds.get(session.id),
      set: async (agent, path) => { setCalls.push([agent.session.id, path]); cwds.set(agent.session.id, path) },
    },
    systemPrompt: { context: value => contexts.push(value) },
    connection: { fetch: { register: route => { routes.set(route.path, route.fetch); return () => {} } } },
    sessionProjections: projectionMock(),
    get: name => name === 'agentPresets'
      ? { composedPreset: value => presetOf.get(value) }
      : name === 'fs' || name === 'shell'
        ? (enforcement ? { sandboxMode: 'workspace-write' } : undefined)
        : undefined,
  }
  ctx.sandboxPolicy = new LearningSandboxPolicy(ctx, { mode: 'danger-full-access', workspaceRoot: '/deployment' })
  apply(ctx, { presetId: 'custom-player', hostPresetId: 'custom-host', toolPrefix: 'mcp__ra2yr__',
    keepSections: ['harness:identity', 'mcp:ra2yr'],
    hostKeepSections: ['harness:identity', 'mcp:ra2yr', 'tool:bash', 'tool:web_search'],
    dropSources: [], denyInHost: [], repoRoot: '' })

  const prepended = events.find(event => event.name === 'agent/pre-step' && event.options?.prepend)
  assert.ok(prepended)
  let baselineCwd
  await prepended.callback({ agent: playerAgent }, async () => {
    baselineCwd = cwds.get(playerSession.id)
    return { kind: 'enter', messages: [] }
  })
  assert.equal(baselineCwd, root, 'first-turn baseline must already run in learning')
  assert.deepEqual(setCalls, [['live', root]])
  assert.equal(playerSession.header.cwd, '/main-project', 'the immutable header is never rewritten')
  assert.deepEqual(ctx.sandboxPolicy.resolve({ session: playerSession }),
    { mode: 'read-only', workspaceRoot: root, sessionId: 'live' })

  // Player: every write, command, skill, web and spawn call is refused.
  for (const name of ['write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch']) {
    assert.match(guard({ agent: playerAgent, name, arguments: {} }), /玩家模式禁止工具/)
  }
  // The role guard and the explicit spawn boundary both deny; keep the assertion
  // independent of which one runs first in the root row.
  assert.match(guard({ agent: playerAgent, name: 'spawn_player', arguments: {} }),
    /玩家模式禁止工具|仅主持可派生玩家/)
  assert.equal(guard({ agent: playerAgent, name: 'read', arguments: {} }), undefined)
  assert.equal(guard({ agent: playerAgent, name: 'mcp__ra2yr__produce', arguments: {} }), undefined)
  assert.match(guard({ agent: playerAgent, name: 'write', arguments: { sandbox_permissions: 'danger-full-access' } }),
    /权限升级/)

  // Host: maintenance tools execute only while the learning sandbox is real.
  assert.equal(guard({ agent: hostAgent, name: 'write', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'edit', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'bash', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'skill', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'web_search', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'spawn_player', arguments: {} }), undefined)
  assert.equal(guard({ agent: hostAgent, name: 'mcp__ra2yr__start_match', arguments: {} }), undefined)
  assert.match(guard({ agent: hostAgent, name: 'spawn_teammate', arguments: {} }), /主持模式禁止工具/)

  enforcement = false
  assert.match(guard({ agent: hostAgent, name: 'write', arguments: {} }), /enforcement/)
  assert.match(guard({ agent: hostAgent, name: 'bash', arguments: {} }), /enforcement/)
  assert.equal(guard({ agent: hostAgent, name: 'read', arguments: {} }), undefined,
    'reading needs no write enforcement')
  enforcement = true

  // The same Session keeps its role when its Agent is replaced.
  playerAgent = makeAgent(playerSession, 'custom-player')
  const replacementHost = makeAgent(hostSession, 'custom-host')
  await prepended.callback({ agent: playerAgent }, async () => ({ kind: 'enter', messages: [] }))
  assert.match(guard({ agent: playerAgent, name: 'write', arguments: {} }), /玩家模式禁止工具/)
  assert.equal(guard({ agent: replacementHost, name: 'write', arguments: {} }), undefined)
  assert.equal(setCalls.length, 1, 'a replacement Agent reuses the already-set learning cwd')

  // A standard Agent is neither moved nor narrowed by this root row.
  const standardSession = { id: 'standard', preset: 'standard', header: Object.freeze({ cwd: '/main-project' }) }
  cwds.set(standardSession.id, '/main-project')
  const standardAgent = makeAgent(standardSession, 'standard')
  await prepended.callback({ agent: standardAgent }, async () => ({ kind: 'enter', messages: [] }))
  assert.equal(cwds.get(standardSession.id), '/main-project')
  assert.equal(guard({ agent: standardAgent, name: 'write', arguments: {} }), undefined)
  assert.equal(guard({ agent: standardAgent, name: 'spawn_teammate', arguments: {} }), undefined)

  // Prompt sections: the player loses non-kept sections; the host keeps them all.
  const assemble = events.find(event => event.name === 'system-prompt/assemble')
  const sections = [{ name: 'harness:identity' }, { name: 'mcp:ra2yr' },
    { name: 'codegraph:excerpt' }, { name: 'tool:web_search' }, { name: 'tool:bash' }]
  // Assembly runs before `agent/pre-step`, so it must commit the directory
  // itself; the callback stands in for the other assembly hooks.
  cwds.set(playerSession.id, '/main-project')
  let assembledCwd
  const playerPrompt = await assemble.callback({}, { agent: playerAgent },
    async () => { assembledCwd = cwds.get(playerSession.id); return { sections } })
  assert.equal(assembledCwd, root, 'assembly must already run in learning')
  assert.deepEqual(playerPrompt.sections.map(section => section.name), ['harness:identity', 'mcp:ra2yr'])
  const hostPrompt = await assemble.callback({}, { agent: replacementHost },
    async () => ({ sections }))
  assert.deepEqual(hostPrompt.sections.map(section => section.name),
    ['harness:identity', 'mcp:ra2yr', 'tool:web_search', 'tool:bash'],
    'the host keeps its own tool guidance but not unrelated plugin sections')
  const standardPrompt = await assemble.callback({}, { agent: standardAgent },
    async () => ({ sections }))
  assert.deepEqual(standardPrompt.sections, sections, 'other presets keep every section')

  // Standing role context names the actual file policy for the host.
  const roleContext = contexts[0]
  assert.match(roleContext.text({ agent: playerAgent }), /玩家模式/)
  const hostText = roleContext.text({ agent: replacementHost })
  assert.match(hostText, /主持模式/)
  assert.match(hostText, /实际文件策略：workspace-write/)

  // A missing learning workspace fails closed for host maintenance calls; a
  // player only reads, and the standing context still reports the failure.
  delete process.env.RA2YR_AGENT_HOME
  assert.match(guard({ agent: replacementHost, name: 'read', arguments: {} }), /初始化/)
  assert.equal(guard({ agent: playerAgent, name: 'read', arguments: {} }), undefined)
  assert.match(roleContext.text({ agent: playerAgent }), /初始化/)
})
