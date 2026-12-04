import assert from 'node:assert/strict'
import { test } from 'node:test'

import { advanceRoute } from '../lib/route-state.js'

const state = () => ({ match: undefined, ended: false })

test('a new match resets the previous channel; ended matches reject late notices', () => {
  const route = state()
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1',
  }), { accepted: true, reset: true })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1',
  }), { accepted: true, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'match_ended', match: 'match-1',
  }), { accepted: true, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-1',
  }), { accepted: false, reset: false })
  assert.deepEqual(advanceRoute(route, {
    notice: 'unit_ready', match: 'match-2',
  }), { accepted: true, reset: true })
  assert.deepEqual(route, { match: 'match-2', ended: false })
})
