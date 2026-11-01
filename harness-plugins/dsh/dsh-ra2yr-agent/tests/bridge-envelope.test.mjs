import assert from 'node:assert/strict'
import { test } from 'node:test'

import { readEnvelope } from '../lib/notice.js'

test('a targeted notice keeps its seat target and epoch', () => {
  const envelope = readEnvelope({
    data: { notice: 'unit_ready', frame: 42, data: { type_name: 'Grizzly' },
            target: 'session-1', epoch: 3, match: 'match-1', urgent: false },
  })
  assert.deepEqual(envelope, {
    notice: 'unit_ready', frame: 42, data: { type_name: 'Grizzly' },
    urgent: false, target: 'session-1', epoch: 3, match: 'match-1',
  })
})

test('a notice without routing fields stays valid', () => {
  assert.deepEqual(readEnvelope({ data: { notice: 'match_started' } }),
                   { notice: 'match_started' })
})

test('malformed routing fields are ignored rather than trusted', () => {
  const envelope = readEnvelope({
    data: { notice: 'unit_ready', target: '', epoch: '2', match: { id: 'not-a-string' } },
  })
  assert.deepEqual(envelope, { notice: 'unit_ready' })
  assert.equal(readEnvelope({ data: { notice: '' } }), undefined)
  assert.equal(readEnvelope({ data: null }), undefined)
})
