import assert from 'node:assert/strict'
import { test } from 'node:test'

import { deliverToSettled } from '../lib/handoff.js'

const deps = overrides => ({
  parentOf: () => ({ id: 'parent' }),
  sender: () => async () => 'message-id',
  warn: () => {},
  ...overrides,
})

test('a settled child is resumed and delivered to', async () => {
  const calls = []
  const delivered = await deliverToSettled(
    deps({
      sender: () => async (parent, target, text, signal) => {
        calls.push({ parent, target, text, aborted: signal.aborted })
        return 'message-id'
      },
    }),
    'child-1',
    'hold the bridge',
  )
  assert.equal(delivered, true)
  assert.deepEqual(calls, [{ parent: { id: 'parent' }, target: 'child-1', text: 'hold the bridge', aborted: false }])
})

test('an unknown parent is not delivered to', async () => {
  let called = false
  const delivered = await deliverToSettled(
    deps({
      parentOf: () => undefined,
      sender: () => async () => { called = true },
    }),
    'child-1',
    'text',
  )
  assert.equal(delivered, false)
  assert.equal(called, false)
})

test('a missing subagent service is a refusal, not a crash', async () => {
  const delivered = await deliverToSettled(
    deps({ sender: () => undefined }), 'child-1', 'text')
  assert.equal(delivered, false)
})

test('a failed delivery is reported and reported as refused', async () => {
  const warnings = []
  const delivered = await deliverToSettled(
    deps({
      warn: message => { warnings.push(message) },
      sender: () => async () => { throw new Error('not a direct child') },
    }),
    'child-1',
    'text',
  )
  assert.equal(delivered, false)
  assert.match(warnings[0], /cold delivery failed.*not a direct child/)
})

test('a stalled delivery is abandoned at the timeout', async () => {
  const delivered = await deliverToSettled(
    deps({
      timeoutMs: 20,
      sender: () => (_parent, _target, _text, signal) => new Promise((resolve, reject) => {
        signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true })
      }),
    }),
    'child-1',
    'text',
  )
  assert.equal(delivered, false)
})
