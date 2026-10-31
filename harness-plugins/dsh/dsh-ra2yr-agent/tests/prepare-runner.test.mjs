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

test('preparation children inherit explicit runtime location environment', async (t) => {
  const previous = { RA2YR_AGENT_HOME: process.env.RA2YR_AGENT_HOME,
    RA2YR_GAME_CONFIG: process.env.RA2YR_GAME_CONFIG }
  t.after(() => {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key]
      else process.env[key] = value
    }
  })
  process.env.RA2YR_AGENT_HOME = '/explicit/runtime'
  process.env.RA2YR_GAME_CONFIG = '/explicit/runtime/config/test.json'
  const runner = new PrepareRunner()
  runner.start(plan('console.log(JSON.stringify([process.env.RA2YR_AGENT_HOME, process.env.RA2YR_GAME_CONFIG]))'))
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.deepEqual(JSON.parse(snapshot.stdout), ['/explicit/runtime', '/explicit/runtime/config/test.json'])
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

test('dispose ends the running snapshot and stale child events cannot affect a new task', async () => {
  const runner = new PrepareRunner()
  runner.start({ ...plan('setTimeout(() => {}, 10_000)'), stages: ['inputs'] })
  runner.dispose()
  assert.equal(runner.snapshot().state, 'failed')
  assert.equal(runner.running, false)
  assert.match(runner.snapshot().message, /插件停止/)
  assert.equal(runner.start(plan('console.log("new task")')), true)
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.match(snapshot.stdout, /new task/)
})

test('progress is visible while running and retains completion timings', async () => {
  const runner = new PrepareRunner()
  runner.start({ ...plan(`
    process.stdout.write('Progress: inputs=running\\n');
    setTimeout(() => {
      process.stdout.write('Timing: inputs=150 ms\\nProgress: inputs=succeeded\\n');
    }, 150);
  `), stages: ['inputs'] })
  const deadline = Date.now() + 5000
  while (runner.snapshot().state === 'running'
    && runner.snapshot().progress.steps[0].state === 'pending' && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 5))
  }
  assert.equal(runner.snapshot().progress.steps[0].state, 'running')
  const snapshot = await settled(runner)
  assert.deepEqual(snapshot.progress.steps[0], { id: 'inputs', state: 'succeeded', durationMs: 150 })
  assert.match(snapshot.stdout, /Progress: inputs=succeeded/)
})

test('failed and timed out children preserve the active step instead of fake completion', async () => {
  for (const timeout of [false, true]) {
    const runner = new PrepareRunner()
    runner.start({ ...plan(timeout
      ? 'console.log("Progress: deploy=running"); setTimeout(() => {}, 10000)'
      : 'console.log("Progress: deploy=running"); process.exitCode = 3', 500), stages: ['deploy', 'record'] })
    const snapshot = await settled(runner)
    assert.equal(snapshot.state, timeout ? 'timeout' : 'failed')
    assert.deepEqual(snapshot.progress.steps.map(step => step.state), ['failed', 'pending'])
  }
})

test('a new task starts with fresh progress after a previous task settles', async () => {
  const runner = new PrepareRunner()
  runner.start({ ...plan('console.log("Progress: inputs=running\\nProgress: inputs=succeeded")'), stages: ['inputs'] })
  assert.equal((await settled(runner)).progress.steps[0].state, 'succeeded')
  runner.start({ ...plan('console.log("legacy output")'), stages: ['inputs'] })
  assert.equal((await settled(runner)).progress.steps[0].state, 'pending')
})

test('stderr log text cannot advance preparation steps', async () => {
  const runner = new PrepareRunner()
  runner.start({ ...plan('console.error("Progress: inputs=running\\nProgress: inputs=succeeded")'), stages: ['inputs'] })
  const snapshot = await settled(runner)
  assert.equal(snapshot.progress.steps[0].state, 'pending')
  assert.match(snapshot.stderr, /Progress:/)
})

test('the output tail is bounded', async () => {
  const runner = new PrepareRunner()
  runner.start(plan('process.stdout.write("x".repeat(20000))'))
  const snapshot = await settled(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.ok(snapshot.stdout.length <= 8192, `tail was ${snapshot.stdout.length} chars`)
})
