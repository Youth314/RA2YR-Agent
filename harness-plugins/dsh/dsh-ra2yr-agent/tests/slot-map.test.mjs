import assert from 'node:assert/strict'
import { test } from 'node:test'
import { fitSlotsToMap, slotsMatchMap } from '../lib/slot-map.js'

const slots = [
  { type: 'agent', start: 0, color: 0 },
  { type: 'computer', start: 1, color: 1, difficulty: 2 },
  { type: 'computer', start: 2, color: 2, difficulty: 0 },
  { type: 'computer', start: 3, color: 3, difficulty: 1 },
]

test('smaller maps reject overflow and an explicit fit clears rather than hides players', () => {
  const before = structuredClone(slots)
  assert.equal(slotsMatchMap(slots, [0, 1]), false)
  const fitted = fitSlotsToMap(slots, [0, 1])
  assert.deepEqual(fitted.map(slot => slot.type), ['agent', 'computer', 'empty', 'empty'])
  assert.equal(slotsMatchMap(fitted, [0, 1]), true)
  assert.deepEqual(slots, before)
  assert.equal(fitted[1].difficulty, 2)
  assert.equal(fitted[1].color, 1)
})

test('non-contiguous map starts are assigned without changing player metadata', () => {
  assert.equal(slotsMatchMap(slots.slice(0, 2), [0, 3]), false)
  const fitted = fitSlotsToMap(slots.slice(0, 2), [0, 3])
  assert.deepEqual(fitted.map(slot => slot.start), [0, 3])
  assert.equal(slotsMatchMap(fitted, [0, 3]), true)
})

test('unknown map slots never discard existing configuration', () => {
  assert.equal(slotsMatchMap(slots, []), true)
  assert.deepEqual(fitSlotsToMap(slots, []), slots)
})
