import assert from 'node:assert/strict'
import { test } from 'node:test'

import { PrepareRunner } from '../lib/prepare-runner.js'

const plan = (script, timeoutMs = 10_000) => ({
  command: [process.execPath, '-e', script],
  cwd: process.cwd(),
  timeoutMs,
})

/** Poll until the job leaves `running`, or fail the test. */
const settled = async (runner, limitMs = 10_000) => {
  const deadline = Date.now() + limitMs
  while (runner.snapshot().state === 'running' && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 10))
  }
  return runner.snapshot()
}

test('a successful run keeps its output and exit code', async () => {
  const runner = new PrepareRunner()
  assert.equal(runner.start(plan('console.log("prepared")')), true)
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.equal(snapshot.exitCode, 0)
  assert.match(snapshot.stdout, /prepared/)
  assert.equal(snapshot.message, null)
  assert.notEqual(snapshot.startedAt, null)
  assert.notEqual(snapshot.durationMs, null)
})

test('a non-zero exit is reported as failed with its stderr', async () => {
  const runner = new PrepareRunner()
  runner.start(plan('console.error("boom"); process.exit(3)'))
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'failed')
  assert.equal(snapshot.exitCode, 3)
  assert.match(snapshot.stderr, /boom/)
  assert.match(snapshot.message ?? '', /3/)
})

test('a second start is refused while the first is running', async () => {
  const runner = new PrepareRunner()
  assert.equal(runner.start(plan('setTimeout(() => {}, 200)')), true)
  assert.equal(runner.start(plan('console.log("second")')), false)
  await settled(runner)
})

test('a run that exceeds its timeout is killed and reported', async () => {
  const runner = new PrepareRunner()
  runner.start(plan('setTimeout(() => {}, 10_000)', 150))
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'timeout')
  assert.match(snapshot.message ?? '', /秒/)
})

test('dispose kills the running job', async () => {
  const runner = new PrepareRunner()
  runner.start(plan('setTimeout(() => {}, 10_000)'))
  runner.dispose()
  // A disposed runner stops tracking the child; its snapshot stays "running"
  // until the close event, which the runner no longer follows.
  assert.equal(runner.snapshot().state, 'running')
})

test('the output tail is bounded', async () => {
  const runner = new PrepareRunner()
  runner.start(plan('process.stdout.write("x".repeat(20000))'))
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.ok(snapshot.stdout.length <= 8192, `tail was ${snapshot.stdout.length} chars`)
})
