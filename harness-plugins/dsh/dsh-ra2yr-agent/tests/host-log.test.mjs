import assert from 'node:assert/strict'
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, statSync, symlinkSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { HostLogger } from '../lib/host-log.js'

const fixture = (options = {}) => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-host-log-'))
  const home = join(root, 'runtime')
  let warnings = 0
  const logger = new HostLogger({ RA2YR_AGENT_HOME: home, RA2YR_RUN_ID: 'run-test',
    RA2YR_SEAT: 'seat-1', RA2YR_BUILD_ID: 'build-test' }, { warn: () => { warnings += 1 }, ...options })
  const directory = join(home, 'logs', logger.context.run_id, logger.context.seat, logger.context.instance_id)
  return { root, home, logger, directory, warnings: () => warnings }
}
const event = (extra = {}) => ({ component: 'host', phase: 'command.start', command: 'connect_game',
  trace_id: 'trace-test', result: 'started', ...extra })
const records = async logger => (await logger.export()).jsonl.trim().split('\n').filter(Boolean).map(line => JSON.parse(line))

test('logging is disabled without explicit HOME and never discovers the user home', async () => {
  const root = mkdtempSync(join(tmpdir(), 'ra2yr-no-host-log-'))
  const user = join(root, 'user')
  const logger = new HostLogger({ HOME: user, USERPROFILE: user })
  logger.emit(event())
  await logger.flush()
  assert.equal(logger.enabled, false)
  assert.equal(existsSync(user), false)
  await assert.rejects(logger.export(), /not configured/)
})

test('events are asynchronously written as bounded, UTC and monotonic versioned allowlisted records', async () => {
  const { logger, directory } = fixture()
  logger.emit(event({ args: { password: 'NEVER_PERSIST_SECRET' }, error: 'NEVER_PERSIST_SECRET',
    resultPayload: 'NEVER_PERSIST_SECRET' }))
  assert.equal(existsSync(directory), false)
  await logger.flush()
  const [record] = await records(logger)
  assert.equal(record.schema_version, 1)
  assert.match(record.wall_time, /^\d{4}-\d\d-\d\dT.*Z$/)
  assert.match(record.mono_ns, /^\d+$/)
  assert.equal(record.run_id, 'run-test')
  assert.equal(record.seat, 'seat-1')
  assert.equal(record.build_id, 'build-test')
  assert.equal(record.process_id, process.pid)
  assert.equal(record.trace_id, 'trace-test')
  assert.equal(record.command, 'connect_game')
  const text = readFileSync(join(directory, 'host.jsonl'), 'utf8')
  assert.equal(text.includes('NEVER_PERSIST_SECRET'), false)
  assert.ok(Buffer.byteLength(text) <= 4096)
  assert.equal(statSync(join(directory, 'host.jsonl')).mode & 0o777, 0o600)
  const child = logger.childEnvironment('process-trace', 'mcp-instance')
  assert.deepEqual(child, { RA2YR_RUN_ID: 'run-test', RA2YR_SEAT: 'seat-1',
    RA2YR_TRACE_ID: 'process-trace', RA2YR_INSTANCE_ID: 'mcp-instance' })
})

test('normal query summaries are opt-in but failures can still be recorded', async () => {
  const { logger } = fixture()
  logger.emit(event({ phase: 'query.summary', content_count: 10 }))
  logger.emit(event({ phase: 'command.end', result: 'error', error_code: 'tool_error' }))
  await logger.flush()
  assert.equal((await records(logger)).length, 1)
  const verbose = fixture({ diagnostics: true }).logger
  verbose.emit(event({ phase: 'query.summary', content_count: 2, payload: 'SECRET' }))
  await verbose.flush()
  assert.equal((await records(verbose))[0].content_count, 2)
})

test('RA2YR_HOST_LOG_QUERIES=errors enables quiet queries unless overridden', () => {
  const quiet = new HostLogger({ RA2YR_HOST_LOG_QUERIES: 'errors' }, { warn: () => {} })
  assert.equal(quiet.quietQueries, true)
  const loud = new HostLogger({ RA2YR_HOST_LOG_QUERIES: 'errors' },
    { quietQueries: false, warn: () => {} })
  assert.equal(loud.quietQueries, false)
  assert.equal(fixture().logger.quietQueries, false)
})

test('queue and record limits drop events without blocking or throwing; warnings are bounded', async () => {
  const { logger, warnings } = fixture({ maxQueue: 2 })
  for (let index = 0; index < 20; index += 1) logger.emit(event())
  assert.equal(logger.stats().dropped, 18)
  await logger.flush()
  assert.equal(logger.stats().written, 2)
  assert.equal(warnings(), 1)
  const tiny = fixture({ maxRecordBytes: 128 })
  tiny.logger.emit(event())
  await tiny.logger.flush()
  assert.equal(tiny.logger.stats().dropped, 1)
  assert.equal(existsSync(tiny.home), false)
})

test('rotation retains at most four bounded files and never cleans historical runs or diagnostics', async () => {
  const { logger, home, directory } = fixture({ maxFileBytes: 1000 })
  const history = join(home, 'logs/old-run/old-seat/old-instance')
  mkdirSync(history, { recursive: true })
  writeFileSync(join(history, 'python.jsonl'), 'historical')
  mkdirSync(join(home, 'diagnostics'), { recursive: true })
  writeFileSync(join(home, 'diagnostics/keep.zip'), 'explicit export')
  for (let index = 0; index < 20; index += 1) logger.emit(event({ trace_id: `trace-${index}` }))
  await logger.flush()
  assert.equal(logger.stats().written, 20)
  const files = readdirSync(directory)
  assert.deepEqual(files.sort(), ['host.jsonl', 'host.jsonl.1', 'host.jsonl.2', 'host.jsonl.3'])
  for (const file of files) assert.ok(statSync(join(directory, file)).size <= 1000)
  const remaining = await records(logger)
  assert.ok(remaining.length < 20)
  assert.equal(remaining.at(-1).trace_id, 'trace-19')
  assert.equal(readFileSync(join(history, 'python.jsonl'), 'utf8'), 'historical')
  assert.equal(readFileSync(join(home, 'diagnostics/keep.zip'), 'utf8'), 'explicit export')
})

test('global quota counts other streams and prevents new instance files without deleting history', async () => {
  const { logger, home, directory, warnings } = fixture({ maxTotalBytes: 1200 })
  const history = join(home, 'logs/previous')
  mkdirSync(history, { recursive: true })
  writeFileSync(join(history, 'python.jsonl'), 'x'.repeat(1200))
  logger.emit(event())
  await logger.flush()
  assert.equal(logger.stats().quotaDropped, 1)
  assert.equal(existsSync(directory), false)
  assert.equal(statSync(join(history, 'python.jsonl')).size, 1200)
  assert.equal(existsSync(join(home, 'logs/.quota-lock')), false)
  assert.equal(warnings(), 1)
})

test('an externally owned quota lock drops this batch and is never removed or waited on', async () => {
  const { logger, home, warnings } = fixture()
  const lock = join(home, 'logs/.quota-lock')
  mkdirSync(lock, { recursive: true })
  logger.emit(event())
  logger.emit(event())
  await logger.flush()
  assert.equal(logger.stats().lockDropped, 2)
  assert.equal(logger.stats().written, 0)
  assert.equal(existsSync(lock), true)
  assert.equal(warnings(), 1)
})

test('quota scans do not follow symlink histories, and logging never escapes HOME through symlinks', async () => {
  const clean = fixture({ maxTotalBytes: 2000 })
  const outside = join(clean.root, 'outside')
  mkdirSync(outside)
  writeFileSync(join(outside, 'large-file'), 'x'.repeat(3000))
  mkdirSync(join(clean.home, 'logs'), { recursive: true })
  symlinkSync(outside, join(clean.home, 'logs/history-link'), 'dir')
  clean.logger.emit(event())
  await clean.logger.flush()
  assert.equal(clean.logger.stats().written, 1)

  const unsafe = fixture()
  mkdirSync(unsafe.home)
  symlinkSync(outside, join(unsafe.home, 'logs'), 'dir')
  assert.doesNotThrow(() => unsafe.logger.emit(event()))
  await assert.doesNotReject(unsafe.logger.flush())
  assert.equal(unsafe.logger.stats().failed, true)
  assert.deepEqual(readdirSync(outside), ['large-file'])
  await assert.rejects(unsafe.logger.export(), /write failed/)
})

test('symlink log files are refused; runtime errors remain isolated and explicit export reports failure', async () => {
  const { logger, root, directory } = fixture()
  const outside = join(root, 'secret.jsonl')
  writeFileSync(outside, 'do not overwrite')
  mkdirSync(directory, { recursive: true })
  symlinkSync(outside, join(directory, 'host.jsonl'))
  logger.emit(event())
  await logger.flush()
  assert.equal(logger.stats().failed, true)
  assert.equal(readFileSync(outside, 'utf8'), 'do not overwrite')
  await assert.rejects(logger.export(), /write failed/)
  logger.emit(event())
  assert.equal(logger.stats().dropped, 2)
})

test('relative HOME and invalid context tokens cannot escape the logging layout', async () => {
  const invalid = new HostLogger({ RA2YR_AGENT_HOME: 'relative/path' }, { warn: () => {} })
  invalid.emit(event())
  await invalid.flush()
  assert.equal(invalid.stats().failed, true)
  await assert.rejects(invalid.export(), /write failed/)
  const { home } = fixture()
  const logger = new HostLogger({ RA2YR_AGENT_HOME: home, RA2YR_RUN_ID: '../outside', RA2YR_SEAT: '../seat' })
  assert.equal(logger.context.seat, 'host')
  assert.notEqual(logger.context.run_id, '../outside')
  logger.emit(event({ command: 'secret\nnot-a-name', trace_id: 'x'.repeat(97), process_id: null }))
  await logger.flush()
  const [record] = await records(logger)
  assert.equal(record.command, null)
  assert.equal(record.trace_id, null)
  assert.equal(record.process_id, null)
})
