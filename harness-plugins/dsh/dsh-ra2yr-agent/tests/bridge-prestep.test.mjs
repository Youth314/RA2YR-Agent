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

function harness({ targetSession = '' } = {}) {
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
  const bridge = createBridge(context, { serverName: 'ra2yr', maxPending: 32, targetSession })
  return { bridge, agents, listeners, warnings, flushed }
}

const settle = () => new Promise(resolve => setImmediate(resolve))

test('pre-step keeps every decision field and appends queued events', async () => {
  const { bridge, agents, listeners, warnings } = harness()
  bridge.notify({ data: { notice: 'unit_ready', target: 'session-1' } })
  await settle()
  assert.equal(warnings.length, 1, 'the event waits while no live Agent holds the session')
  const agent = {
    session: { id: 'session-1' }, status: 'running',
    followup() {}, steer() {}, cancel() {},
  }
  agents.set('session-1', agent)
  const decision = await listeners.get('agent/pre-step')(
    { agent },
    async () => ({
      kind: 'enter',
      messages: [{ id: 'existing' }],
      startsRequestSeries: true,
      extraField: 'kept',
    }),
  )
  assert.equal(decision.kind, 'enter')
  assert.equal(decision.startsRequestSeries, true, 'startsRequestSeries survives the wrapper')
  assert.equal(decision.extraField, 'kept', 'unknown decision fields survive the wrapper')
  assert.equal(decision.messages.length, 2)
  assert.equal(decision.messages[0].id, 'existing')
  assert.equal(decision.messages[1].source.kind, 'ra2yr-mcp-event')
  assert.match(decision.messages[1].content[0].text, /unit_ready/)
})

test('a reject decision passes through unchanged', async () => {
  const { listeners } = harness()
  const reject = { kind: 'reject' }
  const decision = await listeners.get('agent/pre-step')(
    { agent: { session: { id: 'session-1' }, status: 'running' } },
    async () => reject,
  )
  assert.equal(decision, reject)
})

test('an enter decision with an empty queue is returned unchanged', async () => {
  const { listeners } = harness()
  const enter = {
    kind: 'enter',
    messages: [{ id: 'existing' }],
    startsRequestSeries: true,
  }
  const decision = await listeners.get('agent/pre-step')(
    { agent: { session: { id: 'session-1' }, status: 'running' } },
    async () => enter,
  )
  assert.equal(decision, enter)
})
