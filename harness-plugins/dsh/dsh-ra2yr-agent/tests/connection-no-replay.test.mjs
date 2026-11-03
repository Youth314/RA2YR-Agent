import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// Exercise the service's actual connect/use/call path without starting MCP or a Host.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/cordis'
    ? 'export class Service { constructor(ctx) { this.ctx = ctx } }'
    : specifier === '@deepseek-ai/schemastery'
      ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
      : context.parentURL?.endsWith('/lib/connection.js') && specifier === './connector.js'
        ? 'export const open = (...args) => globalThis.__ra2yrNoReplayOpen(...args);'
        : context.parentURL?.endsWith('/lib/connection.js') && specifier === './bridge.js'
          ? 'export const createBridge = () => ({ notify() {}, setOwner() {} });' : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { Ra2yrConnection } = await import('../lib/connection.js')
hooks.deregister()

for (const error of [
  new DOMException('MCP command timed out', 'TimeoutError'),
  new DOMException('MCP command aborted', 'AbortError'),
  new Error('MCP command failed after possible side effect'),
]) {
  test(`${error.name}: submitted calls are never replayed or allowed to dispose shared transport`, async t => {
    let opens = 0, disposes = 0
    const calls = [], closures = [], effects = []
    globalThis.__ra2yrNoReplayOpen = async (_ctx, _config, _notify, _owner, onClose) => {
      const connectionId = ++opens
      closures.push(onClose)
      return {
        instructions: '', tools: [],
        async call(name, args) {
          calls.push({ connectionId, name, args })
          if (calls.length === 1) throw error
          return { content: [{ type: 'text', text: `connection ${connectionId}` }] }
        },
        async dispose() { disposes++ },
      }
    }
    t.after(() => { delete globalThis.__ra2yrNoReplayOpen })
    const connection = new Ra2yrConnection({
      effect: callback => { effects.push(callback()) },
      logger: { error() { assert.fail('ordinary command errors must not enter startup retry') } },
    }, { serverName: 'ra2yr', maxPending: 32, targetSession: '' })
    await connection.whenReady()
    assert.equal(opens, 1)
    const args = { value: 'one submitted mutation' }
    await assert.rejects(connection.call('extension_action', args, undefined, undefined), actual => actual === error)
    assert.deepEqual(calls, [{ connectionId: 1, name: 'extension_action', args }])
    assert.equal(opens, 1, 'command failure must not reconnect or retry')
    assert.equal(disposes, 0, 'command failure must not dispose the shared transport')

    // A protocol-level error need not mean the shared transport is dead.
    await connection.call('extension_action', { value: 'explicit second request' }, undefined, undefined)
    assert.equal(calls.length, 2)
    assert.equal(calls[1].connectionId, 1)
    assert.equal(opens, 1)

    // Only transport onclose invalidates it; the next explicit request reconnects.
    closures[0]()
    const result = await connection.call('extension_action', { value: 'explicit third request' }, undefined, undefined)
    assert.equal(calls.length, 3)
    assert.equal(calls[2].connectionId, 2)
    assert.equal(result.content[0].text, 'connection 2')
    assert.equal(opens, 2)
    assert.equal(disposes, 0)
    for (const effect of effects) effect()
    assert.equal(disposes, 1, 'plugin disposal still owns transport cleanup')
  })
}
