import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

// The plugin entry needs only schema construction, the sandbox policy service
// shape and scope lookups from DSH. Stub those dependencies, not the plugin.
const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : specifier === '@deepseek-ai/dsh-sandbox-policy'
        ? 'export class SandboxPolicyService { static inject = ["sessionProjections"] }'
        : specifier === '@deepseek-ai/cordis'
          ? 'export const resolveConfig = (runtime, value) => value;'
          : specifier === '@deepseek-ai/dsh-scope'
            ? 'export const scopeOf = ctx => ctx.scope; export const scopeParentOf = scope => scope.parent;'
            : null
    return source === null ? nextResolve(specifier, context)
      : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
  },
})
const { apply } = await import('../lib/index.js')
hooks.deregister()

const draft = {
  source_dir: '/game/source',
  target_dir: '/game/target',
  spawner_archive: '/game/spawner.zip',
  map_file: '/game/maps/沙漠.map',
  artifacts_dir: '/game/artifacts',
  windows_python: 'C:\\Python311\\python.exe',
  spawn: {
    players: [
      { type: 'agent', name: '甲', country: 0 },
      { type: 'agent', name: '乙', country: 1 },
      { type: 'computer', name: '电脑', country: 2 },
    ],
  },
}

/** Put a saved configuration under a fresh home and point the plugin at it. */
function configHome(t, content = draft) {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-match-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const home = join(root, 'home')
  mkdirSync(join(home, 'config'), { recursive: true })
  writeFileSync(join(home, 'config', 'game-runtime.local.json'), JSON.stringify(content))
  return home
}

/** A home that does not exist, so the config summary reports `exists: false`. */
function missingHome(t) {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-match-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  return join(root, 'missing-home')
}

/** Select the config location for one test and restore it afterwards. */
function useHome(t, home) {
  const previous = {
    RA2YR_AGENT_HOME: process.env.RA2YR_AGENT_HOME,
    RA2YR_GAME_CONFIG: process.env.RA2YR_GAME_CONFIG,
  }
  process.env.RA2YR_AGENT_HOME = home
  delete process.env.RA2YR_GAME_CONFIG
  t.after(() => {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key]
      else process.env[key] = value
    }
  })
}

/** A successful structured MCP result. */
const ok = value => ({ content: [], structuredContent: value })

/** A successful text-only MCP result, exercising the JSON fallback. */
const text = value => ({ content: [{ type: 'text', text: JSON.stringify(value) }] })

/** A failed MCP tool call carrying the server's own text. */
const failed = message => ({ content: [{ type: 'text', text: message }], isError: true })

/** A connection double that records calls and runs one named handler per tool. */
function fakeConnection() {
  const calls = []
  const handlers = new Map()
  return {
    calls,
    on(name, handler) {
      handlers.set(name, handler)
      return this
    },
    async callAs(caller, name, args) {
      calls.push({ caller, name, args })
      const handler = handlers.get(name)
      if (handler === undefined) throw new Error(`unexpected MCP tool ${name}`)
      return await handler(args)
    },
  }
}

/** One promise whose resolution the test controls, for a slow lifecycle call. */
function deferred() {
  let resolve
  let reject
  const promise = new Promise((onResolve, onReject) => {
    resolve = onResolve
    reject = onReject
  })
  return { promise, resolve, reject }
}

/** Mount the plugin and return the match route call surface. */
function mount(connection) {
  const routes = new Map()
  const context = {
    on: () => {},
    effect: callback => { callback() },
    inject: (_services, callback) => { callback(context) },
    get: name => (name === 'ra2yrConnection' ? connection : undefined),
    logger: { info() {}, warn() {}, error() {} },
    tools: { schemas: () => [], guard: () => () => {} },
    agents: { list: () => [] },
    sessionProjections: { register() {} },
    systemPrompt: { context: () => {} },
    workingDirectory: { get: () => undefined },
    connection: { fetch: { register: route => { routes.set(route.path, route.fetch); return () => {} } } },
  }
  apply(context, {
    repoRoot: '',
    presetId: 'ra2yr',
    hostPresetId: 'ra2yr-host',
    toolPrefix: 'mcp__ra2yr__',
    keepSections: [],
    hostKeepSections: [],
    dropSources: [],
    denyInHost: [],
  })
  return async (method, payload = {}) => {
    const path = `/api/ra2yr-match/${method}`
    const route = routes.get(path)
    assert.ok(route, `missing route ${path}`)
    const response = await route(new Request('http://offline.invalid/api', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        type: 'client-request',
        rpcId: 'test',
        method: `ra2yr-match/${method}`,
        payload,
      }),
    }))
    assert.equal(response.status, 200)
    return (await response.json()).result
  }
}

/** Poll status until a job reaches the expected state. */
async function settle(call, done, timeoutMs = 2000) {
  const deadline = Date.now() + timeoutMs
  for (;;) {
    const result = await call('status')
    assert.equal(result.ok, true, 'status must stay readable while polling a job')
    if (done(result.value)) return result.value
    if (Date.now() > deadline) throw new Error('job did not settle in time')
    await new Promise(resolve => setTimeout(resolve, 5))
  }
}

test('status shapes list_matches and the saved configuration for the panel', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection().on('list_matches', () => text({
    matches: [
      {
        match: 'm1',
        name: '第一场',
        state: 'partial',
        running: true,
        seats: [
          { seat: 1, name: '甲', port: 4000, bound: true, holder: 'session-a',
            directory: '/game/inst-1',
            process: { state: 'running', game: { game_id: 'g1', engine_ready: true } } },
          { seat: 2, name: '乙', port: 4001, bound: false, holder: null,
            directory: '/game/inst-2', process: { state: 'error', message: '端口未响应' } },
        ],
      },
      { match: 'm2', name: '空场', state: 'empty', running: false, seats: [] },
    ],
  }))
  const call = mount(connection)

  const result = await call('status')
  assert.equal(result.ok, true)
  assert.deepEqual(connection.calls, [{ caller: 'ra2yr-ui', name: 'list_matches', args: {} }])
  assert.deepEqual(result.value.config, {
    path: join(home, 'config/game-runtime.local.json'),
    exists: true,
    map: '沙漠.map',
    players: 2,
    parseError: null,
  })
  assert.deepEqual(result.value.matches, [
    {
      id: 'm1',
      name: '第一场',
      state: 'partial',
      running: true,
      seats: [
        { index: 1, name: '甲', port: 4000, bound: true, holder: 'session-a',
          state: 'running', engineReady: true },
        { index: 2, name: '乙', port: 4001, bound: false, holder: null,
          state: 'error', engineReady: false, message: '端口未响应' },
      ],
    },
    { id: 'm2', name: '空场', state: 'empty', running: false, seats: [] },
  ])
  assert.equal(result.value.job, null)
})

test('keys are explicit, plaintext and never part of status', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('list_matches', () => ok({
      matches: [{
        match: 'm1', name: '第一场', state: 'running', running: true,
        seats: [{ seat: 0, name: '甲', port: 4000, bound: false, holder: null,
          process: { state: 'running' } }],
      }],
    }))
    .on('get_seat_keys', () => text({
      match_id: 'm1',
      seats: [
        { seat_index: 0, name: '甲', key: 'plain-key-a' },
        { seat_index: 1, name: '乙' },
      ],
    }))
  const call = mount(connection)

  const status = await call('status')
  assert.equal(JSON.stringify(status.value).includes('plain-key-a'), false)

  const keys = await call('keys', { match: 'm1' })
  assert.equal(keys.ok, true)
  assert.deepEqual(keys.value, {
    match: 'm1',
    seats: [
      { index: 0, name: '甲', key: 'plain-key-a' },
      { index: 1, name: '乙' },
    ],
  })
  assert.deepEqual(connection.calls.at(-1),
    { caller: 'ra2yr-ui', name: 'get_seat_keys', args: { match: 'm1' } })
})

test('a second action is busy, and status does not poll MCP while the job runs', async t => {
  const home = configHome(t)
  useHome(t, home)
  let listed = [{
    match: 'm1', name: '第一场', state: 'stopped', running: false,
    seats: [{ seat: 0, name: '甲', port: 4000, bound: false, holder: null,
      process: { state: 'stopped' } }],
  }]
  const gate = deferred()
  const connection = fakeConnection()
    .on('list_matches', () => ok({ matches: listed }))
    .on('start_match', () => gate.promise)
  const call = mount(connection)

  const before = await call('status')
  assert.equal(before.value.matches[0].state, 'stopped')
  assert.equal(connection.calls.filter(call => call.name === 'list_matches').length, 1)

  const started = await call('start', { match: 'm1' })
  assert.equal(started.ok, true)
  assert.equal(started.value.job.kind, 'start')
  assert.equal(started.value.job.state, 'running')
  assert.equal(typeof started.value.job.startedAt, 'number')
  assert.match(started.value.job.message, /启动/)

  const during = await call('status')
  assert.equal(during.value.job.state, 'running')
  assert.equal(during.value.matches[0].state, 'stopped',
    'status reports the last matches instead of polling while a start runs')
  assert.equal(connection.calls.filter(call => call.name === 'list_matches').length, 1)

  for (const [method, payload] of [['stop', { match: 'm1' }], ['register', {}], ['reset', {}]]) {
    const busy = await call(method, payload)
    assert.equal(busy.ok, false)
    assert.equal(busy.error.code, 'busy')
    assert.match(busy.error.message, /正在进行/)
  }

  listed = [{
    match: 'm1', name: '第一场', state: 'running', running: true,
    seats: [{ seat: 0, name: '甲', port: 4000, bound: true, holder: 'session-a',
      process: { state: 'running' } }],
  }]
  gate.resolve(ok({
    match: 'm1',
    state: 'running',
    running: true,
    seats: [{ seat: 0, process: { state: 'running' } }],
  }))

  const after = await settle(call, value => value.job?.state === 'done')
  assert.equal(after.job.finishedAt >= after.job.startedAt, true)
  assert.match(after.job.message, /已启动/)
  assert.equal(after.matches[0].state, 'running',
    'status reflects the newest list_matches once the job is done')
  assert.equal(connection.calls.filter(call => call.name === 'list_matches').length, 2)
})

test('register starts background work and reports a readable completion', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('register_match', () => ok({
      match_id: 'm1',
      name: '第一场',
      changed: true,
      keys_rotated: true,
      seats: [{ seat_index: 0 }, { seat_index: 1 }],
    }))
    .on('list_matches', () => ok({ matches: [] }))
  const call = mount(connection)

  const accepted = await call('register')
  assert.equal(accepted.ok, true)
  assert.equal(accepted.value.job.kind, 'register')
  assert.equal(accepted.value.job.state, 'running')

  const settled = await settle(call, value => value.job?.state === 'done')
  assert.match(settled.job.message, /已注册/)
  assert.match(settled.job.message, /钥匙/)
  assert.deepEqual(connection.calls[0],
    { caller: 'ra2yr-ui', name: 'register_match', args: {} })
})

test('stop works without a saved config and forwards force', async t => {
  useHome(t, missingHome(t))
  const connection = fakeConnection()
    .on('stop_match', args => ok({
      match: args.match,
      seats: [{ seat: 0, state: 'stopped' }, { seat: 1, state: 'stopped' }],
    }))
    .on('list_matches', () => ok({ matches: [] }))
  const call = mount(connection)

  const accepted = await call('stop', { match: 'm1', force: true })
  assert.equal(accepted.ok, true)
  assert.deepEqual(connection.calls[0],
    { caller: 'ra2yr-ui', name: 'stop_match', args: { match: 'm1', force: true } })

  const settled = await settle(call, value => value.job?.state === 'done')
  assert.match(settled.job.message, /已停止/)
})

test('reset stops every registered match before registering again', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('list_matches', () => ok({ matches: [
      { match: 'm1', name: '第一场', seats: [] },
      { match: 'm2', name: '第二场', seats: [] },
    ] }))
    .on('stop_match', args => ok({
      match: args.match,
      seats: [{ seat: 0, state: 'stopped' }],
    }))
    .on('register_match', () => ok({
      match_id: 'm3',
      changed: true,
      keys_rotated: true,
      seats: [{ seat_index: 0 }, { seat_index: 1 }],
    }))
  const call = mount(connection)

  const accepted = await call('reset')
  assert.equal(accepted.ok, true)
  assert.equal(accepted.value.job.kind, 'reset')
  assert.match(accepted.value.job.message, /重置/)

  const settled = await settle(call, value => value.job?.state === 'done')
  assert.match(settled.job.message, /已重置 2 场旧对局/)
  assert.match(settled.job.message, /钥匙/)

  const lifecycle = connection.calls
    .filter(call => call.name !== 'list_matches')
    .map(call => [call.name, call.args])
  assert.deepEqual(lifecycle, [
    ['stop_match', { match: 'm1' }],
    ['stop_match', { match: 'm2' }],
    ['register_match', {}],
  ])
})

test('reset does not register when a match cannot confirm every seat stopped', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('list_matches', () => ok({ matches: [
      { match: 'm1', name: '第一场', seats: [] },
    ] }))
    .on('stop_match', () => ok({
      match: 'm1',
      seats: [
        { seat: 0, state: 'stopped' },
        { seat: 1, state: 'running', stopped: false },
      ],
    }))
    .on('register_match', () => ok({ match_id: 'm2' }))
  const call = mount(connection)

  await call('reset')
  const settled = await settle(call, value => value.job?.state === 'failed')
  assert.match(settled.job.message, /未创建新注册/)
  assert.match(settled.job.message, /状态未确认/)
  assert.equal(connection.calls.filter(call => call.name === 'register_match').length, 0)
})

test('reset registers when no match is left to stop', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('list_matches', () => ok({ matches: [] }))
    .on('register_match', () => ok({
      match_id: 'm1', changed: true, keys_rotated: true,
      seats: [{ seat_index: 0 }],
    }))
  const call = mount(connection)

  const accepted = await call('reset')
  assert.equal(accepted.ok, true)
  const settled = await settle(call, value => value.job?.state === 'done')
  assert.match(settled.job.message, /已注册/)
  assert.equal(connection.calls.some(call => call.name === 'stop_match'), false)
})

test('a lifecycle result that reports failures ends the job as failed', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
    .on('start_match', () => ok({
      match: 'm1',
      state: 'partial',
      running: true,
      seats: [{ seat: 0, process: { state: 'error', message: '无法启动游戏' } }],
    }))
    .on('list_matches', () => ok({ matches: [] }))
  const call = mount(connection)

  const accepted = await call('start', { match: 'm1' })
  assert.equal(accepted.ok, true)
  const settled = await settle(call, value => value.job?.state === 'failed')
  assert.match(settled.job.message, /未完全成功/)
  assert.match(settled.job.message, /无法启动游戏/)
  assert.equal(typeof settled.job.finishedAt, 'number')
})

test('missing config refuses actions with no_config but status stays readable', async t => {
  const home = missingHome(t)
  useHome(t, home)
  const connection = fakeConnection().on('list_matches', () => ok({ matches: [] }))
  const call = mount(connection)

  const status = await call('status')
  assert.equal(status.ok, true)
  assert.equal(status.value.config.exists, false)
  assert.equal(status.value.config.map, null)
  assert.equal(status.value.config.players, 0)
  assert.match(status.value.config.parseError, /ENOENT/)
  assert.deepEqual(status.value.matches, [])

  for (const [method, payload] of [['register', {}], ['start', { match: 'm1' }], ['reset', {}]]) {
    const refused = await call(method, payload)
    assert.equal(refused.ok, false)
    assert.equal(refused.error.code, 'no_config')
    assert.match(refused.error.message, /保存对局配置/)
  }
  assert.equal(connection.calls.filter(call => call.name !== 'list_matches').length, 0,
    'actions must not reach MCP without a config')
})

test('MCP errors keep status readable and map direct calls to stable codes', async t => {
  const home = configHome(t)
  useHome(t, home)
  const connection = fakeConnection()
  const call = mount(connection)

  connection.on('list_matches', () => failed('解释器拒绝：配置损坏'))
  const tool = await call('status')
  assert.equal(tool.ok, true)
  assert.equal(tool.value.mcp, 'unavailable')
  assert.match(tool.value.mcpError, /解释器拒绝：配置损坏/)
  assert.deepEqual(tool.value.matches, [])

  connection.on('get_seat_keys', () => failed('未知的对局'))
  const keys = await call('keys', { match: 'missing' })
  assert.equal(keys.ok, false)
  assert.equal(keys.error.code, 'tool_failed')
  assert.equal(keys.error.message, '未知的对局')

  connection.on('get_seat_keys', () => { throw new Error('socket closed') })
  const internal = await call('keys', { match: 'missing' })
  assert.equal(internal.ok, false)
  assert.equal(internal.error.code, 'internal')
  assert.equal(internal.error.message, 'socket closed')
})

test('a missing MCP service is readable, and malformed payloads are bad_request', async t => {
  const home = configHome(t)
  useHome(t, home)
  const offline = mount(undefined)
  const status = await offline('status')
  assert.equal(status.ok, true)
  assert.equal(status.value.mcp, 'unavailable')
  assert.match(status.value.mcpError, /连接尚未就绪/)

  const call = mount(fakeConnection())
  for (const [method, payload] of [['start', {}], ['keys', {}], ['stop', { match: 'm1', force: 'yes' }]]) {
    const refused = await call(method, payload)
    assert.equal(refused.ok, false)
    assert.equal(refused.error.code, 'bad_request')
  }
})
