import assert from 'node:assert/strict'
import { test } from 'node:test'

import { advanceRoute } from '../lib/route-state.js'

const state = () => ({ match: undefined, epoch: -1, ended: false })

test('a new match resets the old epoch, while ended matches reject late notices', () => {
  const route = state()
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1', epoch: 4,
  }), { accepted: true, reset: true })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1', epoch: 3,
  }), { accepted: false, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'match_ended', match: 'match-1', epoch: 4,
  }), { accepted: true, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1', epoch: 5,
  }), { accepted: false, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-2', epoch: 1,
  }), { accepted: true, reset: true })
  assert.deepEqual(route, { match: 'match-2', epoch: 1, ended: false })
})

test('a new seat epoch clears its previous event channel', () => {
  const route = state()
  advanceRoute(route, { notice: 'unit_ready', match: 'match-1', epoch: 1 })
  assert.deepEqual(advanceRoute(route, {
    notice: 'seat_lost', match: 'match-1', epoch: 2,
  }), { accepted: true, reset: true })
})
