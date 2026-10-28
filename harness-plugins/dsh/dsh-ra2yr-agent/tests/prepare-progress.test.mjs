import assert from 'node:assert/strict'
import { test } from 'node:test'
import { PrepareProgressTracker, prepareStageOrder } from '../lib/prepare-progress.js'

const stage = (tracker, id) => tracker.snapshot().steps.find(step => step.id === id)

test('stage order follows create, full update and settings-only execution', () => {
  assert.deepEqual(prepareStageOrder('create'), ['inputs', 'process_check', 'display', 'deploy', 'record'])
  assert.deepEqual(prepareStageOrder('update'), ['inputs', 'verify', 'display', 'process_check', 'deploy', 'record'])
  assert.deepEqual(prepareStageOrder('update', 'spawn'), ['inputs', 'display', 'process_check', 'deploy', 'record'])
})

test('chunked CRLF progress retains the parent step and reports nested detail', () => {
  const tracker = new PrepareProgressTracker(['inputs', 'deploy'])
  const initial = tracker.snapshot()
  tracker.push('Progress: inp')
  assert.equal(stage(tracker, 'inputs').state, 'pending')
  tracker.push('uts=running\r\nProgress: vendor=running\n')
  assert.equal(stage(tracker, 'inputs').state, 'running')
  assert.equal(tracker.snapshot().detail, 'vendor')
  tracker.push('Timing: vendor=10 ms\nProgress: vendor=succeeded\n')
  assert.equal(tracker.snapshot().detail, null)
  assert.equal(stage(tracker, 'inputs').state, 'running')
  tracker.push('Progress: scan_resources=running\n')
  assert.equal(tracker.snapshot().detail, 'scan_resources')
  tracker.push('Progress: scan_resources=succeeded\nTiming: inputs=123 ms\nProgress: inputs=succeeded\n')
  assert.deepEqual(stage(tracker, 'inputs'), { id: 'inputs', state: 'succeeded', durationMs: 123 })
  assert.equal(stage(tracker, 'deploy').state, 'pending')
  assert.equal(initial.steps[0].state, 'pending', 'published snapshots must not mutate')
})

test('unknown logs malformed events and oversized lines cannot fabricate progress', () => {
  const tracker = new PrepareProgressTracker(['inputs'])
  tracker.push('log Progress: inputs=running\nProgress: unknown=running\nProgress: inputs=complete\n')
  tracker.push('x'.repeat(513) + 'Progress: inputs=running\n')
  tracker.push('Progress: inputs=succeeded\n')
  assert.equal(stage(tracker, 'inputs').state, 'pending')
  tracker.push('Progress: inputs=running\nTiming: inputs=-1 ms\nTiming: inputs=999999999999999999999 ms\n')
  assert.equal(stage(tracker, 'inputs').durationMs, null)
  tracker.push('Timing: inputs=7 ms\nProgress: inputs=succeeded\nProgress: inputs=running\n')
  assert.deepEqual(stage(tracker, 'inputs'), { id: 'inputs', state: 'succeeded', durationMs: 7 })
})

test('failure or timeout preserves completed work and marks only the active stage failed', () => {
  for (const result of ['failed', 'timeout']) {
    const tracker = new PrepareProgressTracker(['inputs', 'deploy', 'record'])
    tracker.push('Progress: inputs=running\nProgress: inputs=succeeded\nProgress: deploy=running\n')
    const snapshot = tracker.finish(result)
    assert.deepEqual(snapshot.steps.map(step => step.state), ['succeeded', 'failed', 'pending'])
    assert.equal(snapshot.detail, null)
  }
})

test('trailing unterminated event is parsed and skipped stages stay unreported', () => {
  const tracker = new PrepareProgressTracker(['inputs', 'record'])
  tracker.push('Progress: inputs=running\nTiming: inputs=5 ms\nProgress: inputs=succeeded')
  const snapshot = tracker.finish('succeeded')
  assert.equal(snapshot.steps[0].state, 'succeeded')
  assert.equal(snapshot.steps[1].state, 'pending')
})

test('successful exit alone does not invent unreported stage completion', () => {
  const tracker = new PrepareProgressTracker(['inputs', 'record'])
  tracker.push('Progress: inputs=running\n')
  assert.deepEqual(tracker.finish('succeeded').steps.map(step => step.state), ['running', 'pending'])
  const legacy = new PrepareProgressTracker(['inputs'])
  legacy.push('Prepared successfully\n')
  assert.equal(legacy.finish('succeeded').steps[0].state, 'pending')
})

test('events for stages omitted from a scoped plan are ignored', () => {
  const tracker = new PrepareProgressTracker(prepareStageOrder('update', 'spawn'))
  tracker.push('Progress: verify=running\nTiming: verify=0 ms\nProgress: verify=succeeded\n')
  assert.ok(tracker.snapshot().steps.every(step => step.state === 'pending'))
})
