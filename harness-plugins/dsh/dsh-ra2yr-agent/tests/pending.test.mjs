import assert from 'node:assert/strict'
import { test } from 'node:test'

import { MAX_SAMPLES, PendingQueue } from '../lib/pending.js'

const envelope = (notice, frame = 0) => ({ notice, frame })

const entry = (notice, frame = 0) => ({ notice, count: 1, samples: [envelope(notice, frame)] })

test('notices of the same name merge and keep a bounded sample list', () => {
  const queue = new PendingQueue(8)
  assert.equal(queue.push(entry('building_ready_to_place', 0)), 'queued')
  for (let index = 1; index < MAX_SAMPLES + 4; index += 1) {
    assert.equal(queue.push(entry('building_ready_to_place', index)), 'merged')
  }
  assert.equal(queue.size, 1)
  assert.equal(queue.count, MAX_SAMPLES + 4)
  const [merged] = queue.drain()
  assert.equal(merged.count, MAX_SAMPLES + 4)
  assert.equal(merged.samples.length, MAX_SAMPLES)
  assert.equal(merged.samples[0].frame, 0)
})

test('distinct notices queue separately in arrival order', () => {
  const queue = new PendingQueue(8)
  assert.equal(queue.push(entry('low_power')), 'queued')
  assert.equal(queue.push(entry('unit_ready')), 'queued')
  assert.deepEqual(queue.drain().map(item => item.notice), ['low_power', 'unit_ready'])
  assert.equal(queue.size, 0)
  assert.equal(queue.count, 0)
})

test('reaching the cap reports overflow so the caller must deliver', () => {
  const queue = new PendingQueue(2)
  assert.equal(queue.push(entry('a')), 'queued')
  assert.equal(queue.push(entry('b')), 'queued')
  assert.equal(queue.push(entry('c')), 'overflow')
  assert.equal(queue.size, 3)
  assert.equal(queue.drain().length, 3)
})

test('a drained queue starts empty again', () => {
  const queue = new PendingQueue(4)
  queue.push(entry('a'))
  queue.drain()
  assert.equal(queue.push(entry('b')), 'queued')
  assert.deepEqual(queue.drain().map(item => item.notice), ['b'])
})

test('the limit must be a positive integer', () => {
  for (const limit of [0, -1, 1.5, Number.NaN]) {
    assert.throws(() => new PendingQueue(limit), /positive integer/)
  }
})
