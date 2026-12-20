import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// The plugin entry needs only schema construction and the sandbox policy
// service shape from DSH. Stub those dependencies, not the plugin.
const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : specifier === '@deepseek-ai/dsh-sandbox-policy'
        ? 'export class SandboxPolicyService { static inject = ["sessionProjections"] }'
        : specifier === '@deepseek-ai/cordis'
          ? 'export const resolveConfig = (runtime, value) => value;'
          : null
    return source === null ? nextResolve(specifier, context)
      : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
  },
})
const { apply } = await import('../lib/index.js')
hooks.deregister()

const section = (name, order, text, extra = {}) => ({ name, order, text, ...extra })

function harness({ presetId = 'ra2yr', keepSections }) {
  const listeners = new Map()
  const warnings = []
  const context = {
    on(event, handler, options) {
      listeners.set(event, { handler, options })
      return () => {}
    },
    effect(callback) { callback() },
    inject() {},
    get(name) {
      if (name === 'agentPresets') {
        return { composedPreset: agentContext => agentContext.preset }
      }
      return undefined
    },
    logger: {
      info() {},
      error() {},
      warn(message) { warnings.push(message) },
    },
  }
  apply(context, {
    repoRoot: '',
    presetId,
    keepSections,
    dropSources: [],
  })
  const assemble = listeners.get('system-prompt/assemble')
  assert.ok(assemble, 'the entry registers the assemble listener')
  return { assemble, warnings }
}

const upstream = sections => ({
  sections,
  contexts: [{ name: 'runtime-context' }],
  variables: { seat: 1 },
})

test('the preset listener withdraws excluded active sections and preserves order', async () => {
  const { assemble } = harness({ keepSections: ['harness:identity', 'mcp:ra2yr'] })
  const { handler, options } = assemble
  assert.equal(options?.prepend, true)
  const assembled = upstream([
    section('harness:identity', 1, 'identity'),
    section('codegraph:instructions', 2, 'codegraph context'),
    section('mcp:ra2yr', 3, 'game instructions'),
    section('mcp:github', 4, 'github context'),
  ])
  const next = async () => assembled
  const result = await handler({}, { agent: { ctx: { preset: 'ra2yr' } } }, next)
  assert.equal(result.sections.length, 4)
  assert.deepEqual(result.sections.map(entry => entry.name),
    ['harness:identity', 'codegraph:instructions', 'mcp:ra2yr', 'mcp:github'])
  assert.deepEqual(result.sections.map(entry => entry.text),
    ['identity', '', 'game instructions', ''])
  assert.equal(result.sections[0], assembled.sections[0])
  assert.equal(result.sections[2], assembled.sections[2])
  assert.deepEqual(result.contexts, assembled.contexts)
  assert.deepEqual(result.variables, assembled.variables)
})

test('retirement and complete sections pass through the preset filter', async () => {
  const { assemble, warnings } = harness({ keepSections: ['harness:identity'] })
  const retire = section('codegraph:instructions', 2, 'codegraph retired', { retire: true })
  const complete = section('deployment:persona-prefix', 3, 'custom complete prompt', { complete: true })
  const assembled = upstream([
    section('harness:identity', 1, 'identity'),
    retire,
    complete,
    section('mcp:github', 4, 'github context'),
  ])
  const result = await assemble.handler({}, { agent: { ctx: { preset: 'ra2yr' } } },
    async () => assembled)
  assert.equal(result.sections.length, 4)
  assert.equal(result.sections[0], assembled.sections[0])
  assert.equal(result.sections[1], retire)
  assert.equal(result.sections[2], complete)
  assert.equal(result.sections[3].text, '')
  assert.equal(warnings.length, 1)
  assert.match(warnings[0], /complete prompt section "deployment:persona-prefix"/)
  assert.match(warnings[0], /ra2yr/)
})

test('a complete section outside the kept list warns once by name', async () => {
  const { assemble, warnings } = harness({ keepSections: ['harness:identity'] })
  const complete = section('deployment:persona-prefix', 2, 'custom complete prompt', { complete: true })
  const assembled = upstream([complete])
  const context = { agent: { ctx: { preset: 'ra2yr' } } }
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const result = await assemble.handler({}, context, async () => assembled)
    assert.equal(result.sections[0], complete)
  }
  assert.equal(warnings.length, 1)

  const other = section('third-party:complete', 3, 'another complete prompt', { complete: true })
  const result = await assemble.handler({}, context,
    async () => upstream([complete, other]))
  assert.equal(result.sections[1], other)
  assert.equal(warnings.length, 2)
  assert.match(warnings[1], /third-party:complete/)
})

test('a complete section inside the kept list does not warn', async () => {
  const { assemble, warnings } = harness({ keepSections: ['deployment:persona-prefix'] })
  const complete = section('deployment:persona-prefix', 2, 'kept complete prompt', { complete: true })
  const result = await assemble.handler({}, { agent: { ctx: { preset: 'ra2yr' } } },
    async () => upstream([complete]))
  assert.equal(result.sections[0], complete)
  assert.equal(warnings.length, 0)
})

test('non-preset agents and agentless assemblies pass next() through unchanged', async () => {
  const { assemble, warnings } = harness({ keepSections: [] })
  const assembled = upstream([
    section('harness:identity', 1, 'identity'),
    section('codegraph:instructions', 2, 'codegraph context'),
  ])
  const next = async () => assembled

  const other = await assemble.handler({}, { agent: { ctx: { preset: 'other' } } }, next)
  assert.equal(other, assembled)
  assert.equal(other.sections[1].text, 'codegraph context')

  const agentless = await assemble.handler({}, {}, next)
  assert.equal(agentless, assembled)
  assert.equal(agentless.sections[1].text, 'codegraph context')
  assert.equal(warnings.length, 0)
})
