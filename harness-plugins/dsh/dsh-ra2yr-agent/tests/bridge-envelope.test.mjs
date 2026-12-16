import assert from 'node:assert/strict'
import { test } from 'node:test'

import { readEnvelope } from '../lib/notice.js'

test('a targeted notice keeps its seat target and match', () => {
  const envelope = readEnvelope({
    data: { notice: 'unit_ready', frame: 42, data: { type_name: 'Grizzly' },
            target: 'session-1', match: 'match-1', urgent: false },
  })
  assert.deepEqual(envelope, {
    notice: 'unit_ready', frame: 42, data: { type_name: 'Grizzly' },
    urgent: false, target: 'session-1', match: 'match-1',
  })
})

test('a subscription notice keeps its ledger identity', () => {
  const envelope = readEnvelope({
    data: {
      notice: 'game_event', subscription: 'my-sub', event: 'unit_ready',
      frame: 7, id: 12, interrupt: false,
      data: { type_name: 'Grizzly' },
      perception: [{ key: 'EVA_UnitReady' }],
    },
  })
  assert.deepEqual(envelope, {
    notice: 'game_event', frame: 7, data: { type_name: 'Grizzly' },
    event: 'unit_ready', id: 12, interrupt: false, subscription: 'my-sub',
    perception: [{ key: 'EVA_UnitReady' }],
  })
})

test('malformed identity fields are ignored rather than trusted', () => {
  assert.deepEqual(readEnvelope({
    data: { notice: 'game_event', event: '', id: '12', interrupt: 'yes',
            subscription: 5 },
  }), { notice: 'game_event' })
})

test('a notice without routing fields stays valid', () => {
  assert.deepEqual(readEnvelope({ data: { notice: 'match_started' } }),
                   { notice: 'match_started' })
})

test('malformed routing fields are ignored rather than trusted', () => {
  const envelope = readEnvelope({
    data: { notice: 'unit_ready', target: '', match: { id: 'not-a-string' } },
  })
  assert.deepEqual(envelope, { notice: 'unit_ready' })
  assert.equal(readEnvelope({ data: { notice: '' } }), undefined)
  assert.equal(readEnvelope({ data: null }), undefined)
})
