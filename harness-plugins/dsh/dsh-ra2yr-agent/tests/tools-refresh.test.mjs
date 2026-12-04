import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// `tools.js` only needs the definition builder and the config schema at import
// time; both stay stubs so the test can exercise the registry contract alone.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/dsh-mcp-client'
    ? `export const createMcpToolDefinition = (_ctx, options) => ({
         name: options.name,
         description: options.description,
         parameters: options.inputSchema,
         output: { schema: {}, render: () => [] },
         execute: async () => '',
       })`
    : specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { apply } = await import('../lib/tools.js')
hooks.deregister()

test('a refresh republishes the whole tool face without duplicate-name failures', async () => {
  const registered = new Map()
  let notify = () => {}
  const tools = [{ name: 'first', description: 'first', inputSchema: { type: 'object' } }]
  const connection = {
    whenReady: async () => {},
    tools: () => tools,
    onToolsChanged: listener => { notify = listener; return () => {} },
    instructions: () => '',
    call: async () => ({ content: [] }),
  }
  const ctx = {
    ra2yrConnection: connection,
    tools: {
      // The real registry rejects a duplicate name instead of replacing it.
      register(definition) {
        if (registered.has(definition.name)) throw new Error(`duplicate tool ${definition.name}`)
        registered.set(definition.name, definition)
        return () => { registered.delete(definition.name) }
      },
    },
    effect: callback => { callback(); return () => {} },
    systemPrompt: { section: () => () => {}, getSectionOrder: () => 0 },
    logger: { error() {}, warn() {} },
  }
  await apply(ctx, {
    serverName: 'ra2yr', tools: [], includeExtensions: true, failOnStartupError: false,
  })
  assert.deepEqual([...registered.keys()], ['mcp__ra2yr__first'])

  tools.push({ name: 'second', description: 'second', inputSchema: { type: 'object' } })
  notify(tools)
  assert.deepEqual([...registered.keys()].sort(),
    ['mcp__ra2yr__first', 'mcp__ra2yr__second'],
    'the refreshed face replaces the old one and adds the new tool')
})

test('a failed refresh restores the previous tool face instead of leaving zero tools', async () => {
  const registered = new Map()
  let notify = () => {}
  const tools = [{ name: 'first', description: 'first', inputSchema: { type: 'object' } }]
  const connection = {
    whenReady: async () => {},
    tools: () => tools,
    onToolsChanged: listener => { notify = listener; return () => {} },
    instructions: () => '',
    call: async () => ({ content: [] }),
  }
  const errors = []
  const ctx = {
    ra2yrConnection: connection,
    tools: {
      register(definition) {
        if (definition.name.includes('second')) throw new Error('registry refused second')
        if (registered.has(definition.name)) throw new Error(`duplicate tool ${definition.name}`)
        registered.set(definition.name, definition)
        return () => { registered.delete(definition.name) }
      },
    },
    effect: callback => { callback(); return () => {} },
    systemPrompt: { section: () => () => {}, getSectionOrder: () => 0 },
    logger: { error: message => errors.push(message), warn() {} },
  }
  await apply(ctx, {
    serverName: 'ra2yr', tools: [], includeExtensions: true, failOnStartupError: false,
  })
  tools.push({ name: 'second', description: 'second', inputSchema: { type: 'object' } })
  notify(tools)
  assert.deepEqual([...registered.keys()], ['mcp__ra2yr__first'],
    'the previous generation is registered again after the failed refresh')
  assert.equal(errors.length > 0, true)
})
