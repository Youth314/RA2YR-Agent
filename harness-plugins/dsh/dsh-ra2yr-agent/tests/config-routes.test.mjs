import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

// The route adapter needs only schema construction and message creation from DSH.
// Stub those dependencies, not the plugin, and do not start a DSH server.
const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : specifier === '@deepseek-ai/dsh-llm'
        ? 'export const createUserMessage = value => value;'
        : specifier === '@deepseek-ai/dsh-sandbox-policy'
          ? 'export class SandboxPolicyService { static inject = ["sessionProjections"] }'
          : specifier === '@deepseek-ai/cordis'
            ? 'export const resolveConfig = (runtime, value) => value;'
            : specifier === '@deepseek-ai/dsh-scope'
              ? 'export const scopeOf = ctx => ctx.scope; export const scopeParentOf = scope => scope.parent;'
              : specifier === 'zod'
                ? `const schema = new Proxy({ parse: value => value }, { get: (target, key) => key in target ? target[key] : () => schema });
                   export const z = { enum: () => schema, object: () => schema, boolean: () => schema };`
                : specifier === '@deepseek-ai/dsh-session'
                  ? `export const SessionSeq = value => value;
                     export const pluginRecordOf = event => event.ignorable === true && event.type.startsWith('plugin:') ? event : undefined;
                     export const appendPluginRecord = () => { throw new Error('config routes must not write Session mode'); };`
                  : null
    return source === null ? nextResolve(specifier, context)
      : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
  },
})
const { apply } = await import('../lib/index.js')
hooks.deregister()

const mount = (repoRoot) => {
  const routes = new Map()
  const context = {
    on: () => {},
    effect: callback => { callback() },
    inject: (_services, callback) => { callback(context) },
    get: () => undefined,
    tools: { schemas: () => [], guard: () => () => {} },
    agents: { list: () => [] },
    sessionProjections: { register() {} },
    sessions: { get: () => undefined, flush: async () => true },
    sessionPersistence: { open() { throw new Error('config routes must not open Session persistence') } },
    sessionQuery: { observeSession() { throw new Error('config routes must not observe Session mode') } },
    systemPrompt: { context: () => {} },
    connection: { fetch: { register: route => { routes.set(route.path, route.fetch); return () => {} } } },
  }
  apply(context, { repoRoot, presetId: 'ra2yr', hostPresetId: 'ra2yr-host', toolPrefix: 'mcp__ra2yr__',
    keepSections: [], dropSources: [], denyInHost: [] })
  return async (method, payload = {}) => {
    const response = await routes.get(`/api/ra2yr-config/${method}`)(new Request('http://offline.invalid/api', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ type: 'client-request', rpcId: 'test', method: `ra2yr-config/${method}`, payload }),
    }))
    return (await response.json()).result
  }
}

const draft = { source_dir: '/game/source', target_dir: '/game/target', spawner_archive: '/game/spawner.zip',
  map_file: '/game/map.map', artifacts_dir: '/game/artifacts', windows_python: 'C:\\Python311\\python.exe' }

test('missing/invalid HOME cannot crash plugin activation; routes report status or location errors', async (t) => {
  const previous = Object.fromEntries(['RA2YR_AGENT_HOME', 'RA2YR_GAME_CONFIG', 'HOME']
    .map(key => [key, process.env[key]]))
  t.after(() => {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key]
      else process.env[key] = value
    }
  })
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-routes-'))
  const repo = join(root, 'repo')
  mkdirSync(repo)
  const userHome = join(root, 'user-home')
  process.env.HOME = userHome
  delete process.env.RA2YR_AGENT_HOME
  delete process.env.RA2YR_GAME_CONFIG
  const call = mount(repo)
  const status = await call('status')
  assert.equal(status.ok, true)
  assert.equal(status.value.path, join(repo, 'config/game-runtime.local.json'))
  assert.equal(status.value.exists, false)
  assert.equal(existsSync(join(repo, 'config')), false)
  assert.equal(existsSync(userHome), false)

  process.env.RA2YR_AGENT_HOME = 'relative'
  assert.doesNotThrow(() => mount(repo))
  const invalid = await call('status')
  assert.equal(invalid.error.code, 'game-runtime/config-location')
  assert.match(invalid.error.message, /RA2YR_AGENT_HOME/)

  const legacy = join(root, 'legacy.json')
  writeFileSync(legacy, JSON.stringify(draft))
  process.env.RA2YR_GAME_CONFIG = legacy
  const legacyStatus = await call('status')
  assert.equal(legacyStatus.ok, true)
  const refused = await call('save', { baseRevision: legacyStatus.value.revision, content: draft })
  assert.equal(refused.error.code, 'game-runtime/config-location')
  assert.equal(readFileSync(legacy, 'utf8'), JSON.stringify(draft))

  delete process.env.RA2YR_GAME_CONFIG
  const home = join(root, 'runtime')
  process.env.RA2YR_AGENT_HOME = home
  assert.equal((await call('status')).value.path, join(home, 'config/game-runtime.local.json'))
  assert.equal(existsSync(home), false)
  const saved = await call('save', { baseRevision: null, content: draft })
  assert.equal(saved.ok, true)
  assert.deepEqual(JSON.parse(readFileSync(join(home, 'config/game-runtime.local.json'), 'utf8')), draft)
  assert.equal((await call('save', { baseRevision: null, content: draft })).error.code, 'game-runtime/conflict')
  assert.equal(existsSync(userHome), false)
})
