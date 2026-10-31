import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { HostLogger } from '../lib/host-log.js'
import { PrepareRunner } from '../lib/prepare-runner.js'

const settle = async runner => {
  const deadline = Date.now() + 5000
  while (runner.running && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 10))
  assert.equal(runner.running, false)
  return runner.snapshot()
}
const plan = script => ({ command: [process.execPath, '-e', script], cwd: process.cwd(), timeoutMs: 3000 })

test('preparation logs actual process exit and inherited correlation, not argv or output', async () => {
  const home = mkdtempSync(join(tmpdir(), 'ra2yr-prepare-log-'))
  const logger = new HostLogger({ RA2YR_AGENT_HOME: home, RA2YR_RUN_ID: 'run-prepare', RA2YR_SEAT: 'host' })
  const runner = new PrepareRunner(logger)
  runner.start(plan(`
    console.log(JSON.stringify([process.env.RA2YR_RUN_ID, process.env.RA2YR_SEAT,
      process.env.RA2YR_INSTANCE_ID, process.env.RA2YR_TRACE_ID]));
    console.error('SECRET_STDERR'); process.exitCode = 7;
  `))
  const snapshot = await settle(runner)
  assert.equal(snapshot.exitCode, 7)
  assert.match(snapshot.stderr, /SECRET_STDERR/)
  const inherited = JSON.parse(snapshot.stdout)
  const exported = await logger.export()
  assert.equal(exported.jsonl.includes('SECRET'), false)
  const records = exported.jsonl.trim().split('\n').map(line => JSON.parse(line))
  assert.ok(records.every(record => record.command === 'prepare_game'))
  const exit = records.find(record => record.phase === 'process.exit')
  assert.equal(exit.exit_code, 7)
  assert.equal(exit.signal, null)
  assert.ok(exit.process_id > 0)
  assert.deepEqual(inherited, ['run-prepare', 'host', exit.instance_id, exit.trace_id])
  assert.equal(records.find(record => record.phase === 'command.end').result, 'error')
  assert.ok(records.every(record => record.trace_id === exit.trace_id))
})

test('preparation records the actual termination signal without guessing an exit code', async () => {
  const home = mkdtempSync(join(tmpdir(), 'ra2yr-prepare-signal-'))
  const logger = new HostLogger({ RA2YR_AGENT_HOME: home })
  const runner = new PrepareRunner(logger)
  runner.start(plan('process.kill(process.pid, "SIGTERM")'))
  await settle(runner)
  const records = (await logger.export()).jsonl.trim().split('\n').map(line => JSON.parse(line))
  const exit = records.find(record => record.phase === 'process.exit')
  assert.equal(exit.signal, 'SIGTERM')
  assert.equal(exit.exit_code, null)
})

test('log I/O failure cannot change or retry preparation side effects', async () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-prepare-log-fail-'))
  const target = join(root, 'effect')
  const logger = new HostLogger({ RA2YR_AGENT_HOME: 'relative' }, { warn: () => {} })
  const runner = new PrepareRunner(logger)
  runner.start(plan(`require('node:fs').appendFileSync(${JSON.stringify(target)}, 'once'); console.log('success')`))
  const snapshot = await settle(runner)
  assert.equal(snapshot.state, 'succeeded')
  assert.equal(readFileSync(target, 'utf8'), 'once')
  await logger.flush()
  assert.equal(logger.stats().failed, true)
  await assert.rejects(logger.export(), /write failed/)
})
