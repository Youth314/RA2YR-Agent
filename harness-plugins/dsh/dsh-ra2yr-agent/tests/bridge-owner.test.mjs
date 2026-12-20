import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// The bridge only needs message construction and session identity from DSH.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/dsh-llm'
    ? 'export const createUserMessage = input => ({ ...input, id: "message-1" })'
    : specifier === '@deepseek-ai/dsh-session'
      ? 'export const SessionId = value => value'
      : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { createBridge } = await import('../lib/bridge.js')
hooks.deregister()

const agentWith = (id, status = 'idle') => {
  const calls = { followup: [], steer: [], cancel: [] }
  return {
    session: { id }, status, calls,
    followup(message) { calls.followup.push(message) },
    steer(message) { calls.steer.push(message) },
    cancel(...args) { calls.cancel.push(args) },
  }
}

function harness() {
  const agents = new Map()
  const listeners = new Map()
  const warnings = []
  const flushed = []
  const context = {
    on(event, handler) {
      listeners.set(event, handler)
      return () => { listeners.delete(event) }
    },
    get() { return undefined },
    logger: { info() {}, warn(message) { warnings.push(message) }, error() {} },
    agents: {
      get(id) { return agents.get(id) },
      list() { return [...agents.values()] },
    },
    sessions: {
      async flush(session) { flushed.push(session) },
    },
  }
  const bridge = createBridge(context, { serverName: 'ra2yr', maxPending: 32, targetSession: '' })
  return { bridge, agents, listeners, warnings, flushed }
}

const settle = () => new Promise(resolve => setImmediate(resolve))

test('an owner event waits for the resumed Agent and never reaches the disposed one', async () => {
  const { bridge, agents, listeners, warnings, flushed } = harness()
  const disposed = agentWith('session-1')
  bridge.setOwner(disposed)
  agents.delete('session-1')
  bridge.notify({ data: { notice: 'match_started' } })
  await settle()
  assert.equal(warnings.length, 0)
  assert.equal(disposed.calls.followup.length, 0)
  assert.equal(disposed.calls.steer.length, 0)
  assert.equal(disposed.calls.cancel.length, 0)
  assert.equal(flushed.length, 0)

  const resumed = agentWith('session-1')
  agents.set('session-1', resumed)
  listeners.get('agent/status')({ agent: resumed, status: 'idle' })
  await settle()
  assert.equal(disposed.calls.followup.length, 0, 'the disposed Agent is not a delivery target')
  assert.equal(resumed.calls.followup.length, 1)
  assert.equal(resumed.calls.followup[0].source.kind, 'ra2yr-mcp-event')
  assert.match(resumed.calls.followup[0].content[0].text, /match_started/)
  assert.equal(flushed.length, 1)
  assert.equal(flushed[0], resumed.session)
})
