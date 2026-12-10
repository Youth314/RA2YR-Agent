import assert from 'node:assert/strict'
import { mkdtempSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'

import { HostLogger } from '../lib/host-log.js'
import { packageRepositoryRoot } from '../lib/repo-location.js'

const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    const modules = {
      '@deepseek-ai/dsh-subprocess': 'export const scrubbedParentEnv = () => ({PATH:"/stub"});',
      '@modelcontextprotocol/core': 'export const LoggingMessageNotificationParamsSchema = {};',
      '@modelcontextprotocol/client/stdio': `import {PassThrough} from 'node:stream';
        export class StdioClientTransport {
          constructor(params) { this.params = params; this.pid = 4321; this.stderr = new PassThrough(); }
          async start() {}
        }`,
      '@modelcontextprotocol/client': `export class StreamableHTTPClientTransport {}
        export class Client {
          constructor() { globalThis.ra2yrConnectorTest.client = this; }
          setNotificationHandler() {}
          async connect(transport) {
            this.transport = transport;
            globalThis.ra2yrConnectorTest.transport = transport;
            await transport.start?.();
            if (globalThis.ra2yrConnectorTest.hang) await new Promise(() => {});
            if (globalThis.ra2yrConnectorTest.connectError) throw globalThis.ra2yrConnectorTest.connectError;
          }
          getInstructions() { return ''; }
          async listTools() { return {tools: ['connect_seat','query_state','cause_error'].map(name => ({name}))}; }
          async callTool(params) {
            const state = globalThis.ra2yrConnectorTest;
            state.calls.push(params);
            if (state.error) throw state.error;
            return state.result ?? {content:[{type:'text',text:'SECRET_RESULT_PAYLOAD'}]};
          }
          async close() { this.onclose?.(); }
        }`,
    }
    const source = modules[specifier]
    return source === undefined ? nextResolve(specifier, context)
      : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
  },
})
const { open } = await import('../lib/connector.js')
hooks.deregister()

const setup = (diagnostics = false, quietQueries = false) => {
  const home = mkdtempSync(join(tmpdir(), 'ra2yr-connector-log-'))
  const logger = new HostLogger({ RA2YR_AGENT_HOME: home, RA2YR_RUN_ID: 'run-stub', RA2YR_SEAT: 'host' },
    { diagnostics, quietQueries, warn: () => {} })
  globalThis.ra2yrConnectorTest = { calls: [] }
  const context = { logger: { warn: () => {} } }
  const config = { transport: 'stdio', command: '/stub/SECRET_COMMAND', args: ['SECRET_ARGUMENT'],
    cwd: '/stub', env: { SECRET_KEY: 'SECRET_ENV' }, serverName: 'ra2yr', toolCallTimeoutMs: 100,
    startupTimeoutMs: 15_000 }
  return { logger, context, config, state: globalThis.ra2yrConnectorTest }
}
const readRecords = async logger => {
  const exported = await logger.export()
  return { text: exported.jsonl, records: exported.jsonl.trim().split('\n').map(line => JSON.parse(line)) }
}

test('MCP calls correlate through metadata, inherit process context and never persist payloads or stderr', async (t) => {
  const { logger, context, config, state } = setup()
  const stderr = []
  t.mock.method(process.stderr, 'write', chunk => { stderr.push(String(chunk)); return true })
  const connection = await open(context, config, () => {}, () => {}, () => {}, logger)
  const env = state.transport.params.env
  assert.equal(env.RA2YR_RUN_ID, 'run-stub')
  assert.equal(env.RA2YR_SEAT, 'host')
  assert.match(env.RA2YR_INSTANCE_ID, /^mcp-/)
  assert.match(env.RA2YR_TRACE_ID, /^[\w-]+$/)
  await connection.callAs('session-1', 'connect_seat', { password: 'SECRET_ARGUMENT_PAYLOAD' })
  const params = state.calls[0]
  assert.equal(params._meta['ra2yr/client'], 'session-1')
  assert.match(params._meta.ra2yr_trace_id, /^[\w-]+$/)
  assert.equal(params.arguments.ra2yr_trace_id, undefined)
  assert.equal(params.arguments.password, 'SECRET_ARGUMENT_PAYLOAD')
  // Read-only calls are logged by default; failures are always logged.
  await connection.callAs('session-1', 'query_state', {})
  state.result = { isError: true, content: [{ type: 'text', text: 'SECRET_ERROR_PAYLOAD' }] }
  await connection.callAs('session-1', 'query_state', {})
  state.transport.stderr.emit('data', Buffer.from('SECRET_STDERR_TOKEN\n'))
  state.client.onerror(new Error('SECRET_EXCEPTION'))
  assert.match(connection.diagnose().stderrTail, /SECRET_STDERR_TOKEN/)
  await connection.dispose()
  const { records, text } = await readRecords(logger)
  assert.equal(text.includes('SECRET'), false)
  assert.equal(stderr.join('').includes('SECRET'), false)
  const connect = records.filter(record => record.command === 'connect_seat')
  assert.deepEqual(connect.map(record => record.phase), ['command.start', 'command.end'])
  assert.equal(connect[0].trace_id, params._meta.ra2yr_trace_id)
  assert.equal(connect[1].trace_id, connect[0].trace_id)
  const queryRecords = records.filter(record => record.command === 'query_state')
  assert.deepEqual(queryRecords.map(record => record.phase),
    ['command.start', 'command.end', 'command.start', 'command.end'])
  assert.equal(queryRecords[3].result, 'error')
  const exit = records.find(record => record.phase === 'process.exit')
  assert.equal(exit.exit_code, null)
  assert.equal(exit.signal, null)
  assert.equal(exit.reason, 'unavailable')
  assert.equal(exit.process_id, 4321)
})

test('quietQueries suppresses only successful read-only calls', async () => {
  const { logger, context, config, state } = setup(false, true)
  const connection = await open(context, config, () => {}, () => {}, () => {}, logger)
  await connection.callAs('session', 'query_state', {})
  state.result = { isError: true, content: [] }
  await connection.callAs('session', 'query_state', {})
  const { records } = await readRecords(logger)
  const query = records.filter(record => record.command === 'query_state')
  assert.deepEqual(query.map(record => record.phase), ['command.end'])
  assert.equal(query[0].result, 'error')
})

test('query diagnostics contain only counts and failures preserve the original thrown error', async () => {
  const { logger, context, config, state } = setup(true)
  const connection = await open(context, config, () => {}, () => {}, () => {}, logger)
  await connection.callAs('session', 'query_state', { raw: 'SECRET_ARGUMENT' })
  const original = new Error('SECRET_THROWN_ERROR')
  state.error = original
  await assert.rejects(connection.callAs('session', 'cause_error', {}), error => error === original)
  assert.equal(state.calls.length, 2)
  const { records, text } = await readRecords(logger)
  assert.equal(records.find(record => record.phase === 'query.summary').content_count, 1)
  assert.equal(records.find(record => record.command === 'cause_error' && record.phase === 'command.end').error_code,
    'tool_failed')
  assert.equal(text.includes('SECRET'), false)
})

test('logging failures do not fail, retry or alter a successful MCP command', async () => {
  const { context, config, state } = setup()
  const logger = new HostLogger({ RA2YR_AGENT_HOME: 'relative' }, { warn: () => {} })
  const connection = await open(context, config, () => {}, () => {}, () => {}, logger)
  const result = await connection.callAs('session', 'connect_seat', { secret: 'SECRET' })
  assert.equal(result.content[0].text, 'SECRET_RESULT_PAYLOAD')
  await logger.flush()
  assert.equal(state.calls.length, 1)
  assert.equal(logger.stats().failed, true)
  await assert.rejects(logger.export(), /write failed/)
})

test('stdio launcher uses the linked package repository when the configured cwd is invalid', async () => {
  const { logger, context, config, state } = setup()
  config.cwd = '/not-a-checkout'
  config.args = ['scripts/run_mcp.py']
  const connection = await open(context, config, () => {}, () => {}, () => {}, logger)
  assert.equal(state.transport.params.cwd, packageRepositoryRoot())
  await connection.dispose()
})

test('startup timeout rejects instead of waiting forever', async () => {
  const { logger, context, config, state } = setup()
  config.startupTimeoutMs = 25
  state.hang = true
  const started = Date.now()
  await assert.rejects(open(context, config, () => {}, () => {}, () => {}, logger),
    /did not answer initialize within 25ms/)
  assert.ok(Date.now() - started < 1000)
})

test('connection startup failures are classified without storing arbitrary error text', async () => {
  const { logger, context, config, state } = setup()
  const original = new Error('SECRET_CONNECT_ERROR')
  state.connectError = original
  await assert.rejects(open(context, config, () => {}, () => {}, () => {}, logger), error => error === original)
  const { records, text } = await readRecords(logger)
  assert.equal(records.at(-1).error_code, 'connect_failed')
  assert.equal(text.includes('SECRET'), false)
})
