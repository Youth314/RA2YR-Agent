import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// The adapter only needs the tool builder, the abort error class and schema
// construction at import time. Everything else is a fake context.
const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    const source = specifier === '@deepseek-ai/dsh-tools'
      ? `export const TOOL_ABORTED = 'ABORTED';
         export const defineTool = options => ({ ...options });`
      : specifier === '@deepseek-ai/dsh-llm'
        ? `export class HarnessError extends Error {
             constructor(message, code, options) {
               super(message, options);
               this.code = code;
               this.name = new.target.name;
             }
           }`
        : specifier === '@deepseek-ai/schemastery'
          ? 'const chain = new Proxy(() => chain, { get: () => chain }); export default chain;'
          : specifier === '@deepseek-ai/dsh-mcp-client'
            ? 'export const createMcpToolDefinition = () => ({})'
            : null
    return source === null ? nextResolve(specifier, context)
      : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
  },
})
const { apply } = await import('../lib/game-python.js')
hooks.deregister()

const ok = value => ({ content: [], structuredContent: value })
const failed = message => ({ content: [{ type: 'text', text: message }], isError: true })

/** Build one `game_python_read` response body. */
function readPayload({
  runId = 'run-1', chunks = [], nextCursor = 0, eof = false, status = 'running',
  exception = null, lost = false, workspace = '/ws',
} = {}) {
  return {
    run_id: runId,
    chunks: chunks.map((chunk, index) => ({
      seq: index + 1,
      stream: chunk.stream ?? 'stdout',
      text: chunk.text,
    })),
    next_cursor: nextCursor,
    eof,
    status,
    exception,
    lost,
    workspace,
  }
}

/** A connection double recording both caller shapes and dispatching by tool name. */
function fakeConnection() {
  const calls = []
  const handlers = new Map()
  return {
    calls,
    on(name, handler) {
      handlers.set(name, handler)
      return this
    },
    async call(name, args, agent, signal) {
      calls.push({ kind: 'call', name, args, agent, signal })
      const handler = handlers.get(name)
      if (handler === undefined) throw new Error(`unexpected MCP call ${name}`)
      return await handler(args)
    },
    async callAs(caller, name, args) {
      calls.push({ kind: 'callAs', caller, name, args })
      const handler = handlers.get(name)
      if (handler === undefined) throw new Error(`unexpected MCP callAs ${name}`)
      return await handler(args)
    },
  }
}

/** A minimal job registry with the consuming read, wait, kill and remove semantics. */
function fakeJobs(options = {}) {
  const records = new Map()
  const order = []
  const starts = []
  const waits = []
  const reads = []
  const removes = []
  const kills = []
  let counter = 0
  const terminal = record => record.status !== 'running' && record.status !== 'stopping'
  const view = record => ({
    id: record.id,
    kind: 'game_python',
    label: record.label,
    ...(record.owner !== undefined ? { owner: record.owner } : {}),
    status: record.status,
    ...(record.detail !== undefined ? { detail: record.detail } : {}),
    startedAt: record.startedAt,
    ...(record.finishedAt !== undefined ? { finishedAt: record.finishedAt } : {}),
    ...(record.outputLimitBytes !== undefined ? { outputLimitBytes: record.outputLimitBytes } : {}),
    output: { total: record.total, earliest: 0 },
  })
  const notify = record => {
    for (const waiter of [...record.waiters]) waiter()
  }
  const registry = {
    records, starts, waits, reads, removes, kills,
    start(spec) {
      starts.push(spec)
      const id = `game_python-${++counter}`
      const record = {
        id,
        label: spec.label,
        owner: spec.owner,
        status: 'running',
        detail: undefined,
        startedAt: Date.now(),
        finishedAt: undefined,
        outputLimitBytes: spec.outputLimitBytes,
        chunks: [],
        pendingChunks: [],
        total: 0,
        result: undefined,
        resultDelivered: false,
        waiters: new Set(),
        settled: false,
        hooks: undefined,
      }
      const handle = {
        id,
        append(text, appendOptions) {
          record.total += Buffer.byteLength(text, 'utf8')
          const chunk = {
            text,
            ...(appendOptions?.channel !== undefined ? { channel: appendOptions.channel } : {}),
            ...(appendOptions?.gapBefore === true ? { gapBefore: true } : {}),
          }
          record.chunks.push(chunk)
          record.pendingChunks.push(chunk)
        },
        updateProgress() {},
      }
      records.set(id, record)
      order.push(id)
      record.hooks = spec.run(handle)
      record.hooks.done.then(outcome => {
        if (record.settled) return
        record.settled = true
        record.status = outcome.status
        record.detail = outcome.detail
        record.result = outcome.result
        record.finishedAt = Date.now()
        notify(record)
      })
      return id
    },
    wait(id, timeoutMs, owner, signal) {
      const record = records.get(id)
      if (record === undefined) return Promise.reject(new Error(`unknown job ${id}`))
      waits.push({ id, timeoutMs, owner, signal })
      if (terminal(record)) return Promise.resolve(view(record))
      if (options.waitReturnsRunning === true) {
        return new Promise(resolve => {
          setTimeout(() => resolve(view(record)), options.waitReturnsRunningMs ?? 5)
        })
      }
      return new Promise((resolve, reject) => {
        let done = false
        let timer
        const cleanup = () => {
          record.waiters.delete(check)
          if (timer !== undefined) clearTimeout(timer)
          signal?.removeEventListener('abort', onAbort)
        }
        const finish = (settle, value) => {
          if (done) return
          done = true
          cleanup()
          settle(value)
        }
        const check = () => {
          if (terminal(record)) finish(resolve, view(record))
        }
        const onAbort = () => finish(reject, new Error('wait aborted'))
        record.waiters.add(check)
        timer = setTimeout(() => finish(resolve, view(record)),
          Math.min(timeoutMs, options.waitTimeoutCapMs ?? timeoutMs))
        if (signal?.aborted === true) onAbort()
        else signal?.addEventListener('abort', onAbort, { once: true })
      })
    },
    read(id, owner) {
      const record = records.get(id)
      if (record === undefined) throw new Error(`unknown job ${id}`)
      reads.push({ id, owner })
      const chunks = record.pendingChunks.splice(0)
      const result = record.resultDelivered ? undefined : record.result
      record.resultDelivered = true
      return {
        chunks,
        lossy: false,
        ...(result !== undefined ? { result } : {}),
        job: view(record),
      }
    },
    remove(id, owner) {
      const record = records.get(id)
      if (record === undefined) throw new Error(`unknown job ${id}`)
      if (!terminal(record)) throw new Error('job still running')
      removes.push({ id, owner })
      records.delete(id)
    },
    kill(id, owner, reason) {
      const record = records.get(id)
      if (record === undefined) throw new Error(`unknown job ${id}`)
      kills.push({ id, owner, reason })
      if (terminal(record)) return 'already-finished'
      record.status = 'stopping'
      record.hooks.cancel(reason)
      return 'requested'
    },
    list() {
      return order.filter(id => records.has(id)).map(id => view(records.get(id)))
    },
  }
  return registry
}

/** Mount the adapter with fakes and capture its registered tool. */
function mountTool(options = {}) {
  const connection = options.connection ?? fakeConnection()
  const jobs = 'jobs' in options ? options.jobs : fakeJobs()
  const registered = new Map()
  const errors = []
  const cleanups = []
  const ctx = {
    jobs,
    ra2yrConnection: connection,
    tools: {
      register(definition) {
        if (registered.has(definition.name)) throw new Error(`duplicate tool ${definition.name}`)
        registered.set(definition.name, definition)
        return () => { registered.delete(definition.name) }
      },
    },
    inject(services, callback) {
      if (!services.includes('jobs') || jobs === undefined) return
      callback({ ...ctx, jobs })
    },
    effect(callback) {
      const cleanup = callback()
      if (typeof cleanup === 'function') cleanups.push(cleanup)
      return () => {}
    },
    get(name) {
      if (name === 'jobs') return jobs
      if (name === 'ra2yrConnection') return connection
      return undefined
    },
    logger: {
      info() {},
      warn() {},
      error(message) { errors.push(String(message)) },
    },
  }
  const serverName = options.serverName ?? 'ra2yr'
  apply(ctx, { serverName })
  return {
    connection,
    jobs,
    registered,
    errors,
    tool: registered.get(`mcp__${serverName}__game_python`),
    dispose() {
      for (const cleanup of cleanups.splice(0)) cleanup()
    },
  }
}

/** One tool execution context carrying the identity fields the adapter reads. */
function execution(overrides = {}) {
  return {
    callId: 'call-1',
    rootCallId: 'root-1',
    name: 'mcp__ra2yr__game_python',
    arguments: {},
    agent: { id: 'session-a' },
    signal: new AbortController().signal,
    ...overrides,
  }
}

/** Poll until a predicate holds, so tests do not depend on fixed sleep lengths. */
async function waitFor(predicate, message = 'condition', timeoutMs = 2000) {
  const deadline = Date.now() + timeoutMs
  while (!predicate()) {
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${message}`)
    await new Promise(resolve => setTimeout(resolve, 5))
  }
}

test('a foreground run waits, reads its chunks, removes the job and returns the script result', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', (() => {
      let calls = 0
      return () => {
        calls += 1
        if (calls === 1) {
          return ok(readPayload({
            chunks: [
              { stream: 'stdout', text: 'hello\n' },
              { stream: 'stderr', text: 'warn\n' },
            ],
            nextCursor: 3,
            eof: true,
            status: 'ok',
          }))
        }
        return ok(readPayload({ nextCursor: 3, eof: true, status: 'ok' }))
      }
    })())
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const exec = execution()
  const result = await mounted.tool.execute({ code: 'print("hello")', timeout_s: 2 }, exec)
  assert.deepEqual(result, {
    kind: 'foreground',
    status: 'ok',
    stdout: 'hello\n',
    stderr: 'warn\n',
    exception: null,
    last_call_may_have_submitted: false,
    workspace: '/ws',
  })

  const startCall = connection.calls.find(call => call.name === 'game_python_start')
  assert.ok(startCall)
  assert.equal(startCall.kind, 'call')
  assert.equal(startCall.agent.id, 'session-a')
  assert.equal(startCall.signal, exec.signal)
  assert.deepEqual(Object.keys(startCall.args).sort(),
    ['code', 'exclusive', 'request_id'])
  assert.equal(startCall.args.code, 'print("hello")')
  assert.equal(startCall.args.exclusive, false)
  assert.match(startCall.args.request_id, /^[0-9a-f-]{36}$/)

  const readCalls = connection.calls.filter(call => call.name === 'game_python_read')
  assert.equal(readCalls.length, 2)
  assert.deepEqual(readCalls.map(call => call.kind), ['callAs', 'callAs'])
  assert.deepEqual(readCalls.map(call => call.caller), ['session-a', 'session-a'])
  assert.deepEqual(readCalls.map(call => call.args), [
    { run_id: 'run-1', cursor: 0 },
    { run_id: 'run-1', cursor: 3 },
  ])

  assert.equal(jobs.waits.length, 1)
  assert.equal(jobs.waits[0].timeoutMs, 2000)
  assert.equal(jobs.waits[0].owner, 'session-a')
  assert.equal(jobs.waits[0].signal, exec.signal)
  assert.equal(jobs.reads.length, 1)
  assert.equal(jobs.removes.length, 1)
  assert.equal(jobs.removes[0].id, 'game_python-1')
  assert.equal(jobs.starts[0].kind, 'game_python')
  assert.equal(jobs.starts[0].owner, 'session-a')
  assert.equal(jobs.starts[0].outputLimitBytes, 262144)
  assert.deepEqual(jobs.starts[0].toolCall, { callId: 'call-1', rootCallId: 'root-1' })
  assert.match(mounted.tool.output.render({}, result)[0].text, /hello/)
})

test('a foreground wait that times out promotes the job instead of killing the run', async t => {
  const connection = fakeConnection()
  let cancelled = false
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_cancel', () => {
      cancelled = true
      return ok({ run_id: 'run-1', outcome: 'cancellation-requested', status: 'running' })
    })
    .on('game_python_read', () => ok(cancelled
      ? readPayload({ eof: true, status: 'cancelled' })
      : readPayload({
        chunks: [{ stream: 'stdout', text: 'partial\n' }],
        nextCursor: 2,
        eof: false,
        status: 'running',
      })))
  const jobs = fakeJobs({ waitReturnsRunning: true })
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute(
    { code: 'long_running()', timeout_s: 3 }, execution())
  assert.equal(result.kind, 'promoted')
  assert.equal(result.jobId, 'game_python-1')
  assert.equal(result.timeoutMs, 3000)
  assert.match(result.output, /partial/)
  assert.equal(jobs.waits.length, 1)
  assert.equal(jobs.waits[0].timeoutMs, 3000)
  assert.equal(jobs.reads.length, 1)
  assert.equal(jobs.removes.length, 0)
  assert.ok(jobs.records.has('game_python-1'))
  const rendered = mounted.tool.output.render({}, result)[0].text
  assert.match(rendered, /partial/)
  assert.match(rendered, /job_output/)
  assert.match(rendered, /job_kill/)

  const record = jobs.records.get('game_python-1')
  jobs.kill('game_python-1', 'session-a', 'test finished')
  const outcome = await record.hooks.done
  assert.equal(outcome.status, 'killed')
})

test('aborting a foreground call kills the job, waits for settlement, removes it and throws TOOL_ABORTED', async t => {
  const controller = new AbortController()
  const connection = fakeConnection()
  let cancelled = false
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_cancel', () => {
      cancelled = true
      return ok({ run_id: 'run-1', outcome: 'cancellation-requested', status: 'running' })
    })
    .on('game_python_read', () => ok(cancelled
      ? readPayload({ eof: true, status: 'cancelled' })
      : readPayload({ eof: false, status: 'running' })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const pending = mounted.tool.execute({ code: 'sleep()' }, execution({ signal: controller.signal }))
  await waitFor(() => jobs.waits.length === 1, 'the foreground wait')
  controller.abort()
  await assert.rejects(pending, error => {
    assert.equal(error.code, 'ABORTED')
    assert.equal(error.name, 'AbortError')
    return true
  })

  assert.equal(jobs.kills.length, 1)
  assert.equal(jobs.kills[0].reason, 'tool call aborted')
  assert.equal(jobs.waits.length, 2)
  assert.equal(jobs.waits[1].signal, undefined)
  assert.equal(jobs.removes.length, 1)
  assert.equal(jobs.records.has('game_python-1'), false)
  assert.ok(connection.calls.some(call => call.kind === 'callAs'
    && call.name === 'game_python_cancel'
    && call.args.run_id === 'run-1'))
})

test('run_in_background returns a job id immediately and keeps the job collectable', async t => {
  const connection = fakeConnection()
  let reads = 0
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => {
      reads += 1
      if (reads === 1) {
        return ok(readPayload({
          chunks: [{ stream: 'stdout', text: 'one\n' }],
          nextCursor: 2,
          eof: false,
          status: 'running',
        }))
      }
      return ok(readPayload({ nextCursor: 2, eof: true, status: 'ok' }))
    })
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute(
    { code: 'for x in range(1): print(x)', run_in_background: true, timeout_s: 1 },
    execution())
  assert.deepEqual(result, {
    kind: 'background',
    jobId: 'game_python-1',
    label: 'for x in range(1): print(x)',
  })
  assert.equal(jobs.waits.length, 0)
  assert.equal(jobs.removes.length, 0)

  const record = jobs.records.get('game_python-1')
  const outcome = await record.hooks.done
  assert.equal(outcome.status, 'completed')
  assert.equal(outcome.detail, 'ok')
  assert.equal(record.status, 'completed')
  assert.deepEqual(record.chunks, [{ text: 'one\n', channel: 'stdout' }])
  assert.equal(reads, 2)
  assert.match(mounted.tool.output.render({}, result)[0].text, /started background job/)
})

test('polling appends stdout and stderr and performs the final read before resolving done', async t => {
  const connection = fakeConnection()
  let reads = 0
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => {
      reads += 1
      if (reads === 1) {
        return ok(readPayload({
          chunks: [{ stream: 'stdout', text: 'out-1\n' }],
          nextCursor: 2,
          eof: true,
          status: 'ok',
        }))
      }
      if (reads === 2) {
        return ok(readPayload({
          chunks: [{ stream: 'stderr', text: 'err-2\n' }],
          nextCursor: 3,
          eof: true,
          status: 'ok',
        }))
      }
      return ok(readPayload({ nextCursor: 3, eof: true, status: 'ok' }))
    })
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute(
    { code: 'mixed()', run_in_background: true }, execution())
  const record = jobs.records.get(result.jobId)
  const outcome = await record.hooks.done
  assert.equal(outcome.status, 'completed')
  assert.equal(reads, 3, 'a final empty read consumes the terminal boundary')
  assert.deepEqual(record.chunks, [
    { text: 'out-1\n', channel: 'stdout' },
    { text: 'err-2\n', channel: 'stderr' },
  ])
  assert.deepEqual(connection.calls
    .filter(call => call.name === 'game_python_read')
    .map(call => call.args.cursor), [0, 2, 3])
})

test('lost output marks the first append of a read and carries over until a chunk arrives', async t => {
  const connection = fakeConnection()
  let reads = 0
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => {
      reads += 1
      if (reads === 1) {
        return ok(readPayload({
          chunks: [
            { stream: 'stdout', text: 'a' },
            { stream: 'stdout', text: 'b' },
          ],
          nextCursor: 3,
          eof: false,
          lost: true,
          status: 'running',
        }))
      }
      if (reads === 2) {
        return ok(readPayload({ nextCursor: 3, eof: false, lost: true, status: 'running' }))
      }
      if (reads === 3) {
        return ok(readPayload({
          chunks: [{ stream: 'stdout', text: 'c' }],
          nextCursor: 4,
          eof: true,
          status: 'ok',
        }))
      }
      return ok(readPayload({ nextCursor: 4, eof: true, status: 'ok' }))
    })
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute(
    { code: 'lossy()', run_in_background: true }, execution())
  const record = jobs.records.get(result.jobId)
  const outcome = await record.hooks.done
  assert.equal(outcome.status, 'completed')
  assert.equal(reads, 4)
  assert.deepEqual(record.chunks, [
    { text: 'a', channel: 'stdout', gapBefore: true },
    { text: 'b', channel: 'stdout' },
    { text: 'c', channel: 'stdout', gapBefore: true },
  ])
})

test('killing a background job cancels the remote run and settles the job as killed', async t => {
  const connection = fakeConnection()
  let cancelled = false
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_cancel', () => {
      cancelled = true
      return ok({ run_id: 'run-1', outcome: 'cancellation-requested', status: 'running' })
    })
    .on('game_python_read', () => ok(cancelled
      ? readPayload({ eof: true, status: 'cancelled' })
      : readPayload({ eof: false, status: 'running' })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute(
    { code: 'forever()', run_in_background: true }, execution())
  const record = jobs.records.get(result.jobId)
  const done = record.hooks.done
  jobs.kill(result.jobId, 'session-a', 'stop now')
  const outcome = await done
  assert.equal(outcome.status, 'killed')
  assert.equal(outcome.detail, 'cancelled: stop now')
  assert.equal(record.status, 'killed')
  const cancelCall = connection.calls.find(call => call.name === 'game_python_cancel')
  assert.ok(cancelCall)
  assert.equal(cancelCall.kind, 'callAs')
  assert.equal(cancelCall.caller, 'session-a')
  assert.deepEqual(cancelCall.args, { run_id: 'run-1', reason: 'stop now' })
})

test('a lost start response is recovered through current and the request id', async t => {
  const connection = fakeConnection()
  let startArgs
  connection
    .on('game_python_start', args => {
      startArgs = args
      throw new Error('socket closed')
    })
    .on('game_python_current', args => {
      assert.deepEqual(args, { request_id: startArgs.request_id })
      return ok({
        runs: [],
        run_id: 'run-9', request_id: startArgs.request_id, status: 'running',
        run: { run_id: 'run-9', workspace: '/recovered' },
      })
    })
    .on('game_python_read', () => ok(readPayload({
      runId: 'run-9', eof: true, status: 'ok', workspace: '/recovered',
    })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const result = await mounted.tool.execute({ code: 'maybe_started()' }, execution())
  assert.equal(result.kind, 'foreground')
  assert.equal(result.status, 'ok')
  assert.equal(result.workspace, '/recovered')
  assert.equal(jobs.starts.length, 1)
  const currentCall = connection.calls.find(call => call.name === 'game_python_current')
  assert.ok(currentCall)
  assert.equal(currentCall.kind, 'callAs')
  assert.equal(currentCall.caller, 'session-a')
  assert.equal(connection.calls.some(call => call.name === 'game_python_cancel'), false)
  assert.ok(connection.calls.some(call => call.kind === 'callAs'
    && call.name === 'game_python_read'
    && call.args.run_id === 'run-9'))
})

test('an unrecoverable start response fails without creating a job', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => { throw new Error('socket closed') })
    .on('game_python_current', () => ok({ runs: [], request_id: 'x', run_id: null, status: 'missing' }))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  await assert.rejects(
    mounted.tool.execute({ code: 'never_started()' }, execution()),
    /socket closed/)
  assert.equal(jobs.starts.length, 0)
  assert.equal(connection.calls.some(call => call.name === 'game_python_cancel'), false)
})

test('run_limit is a control error and is not looked up or retried', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => failed('run_limit: 4 model runs are active'))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  await assert.rejects(
    mounted.tool.execute({ code: 'over_limit()' }, execution()),
    /run_limit/)
  assert.equal(connection.calls.some(call => call.name === 'game_python_current'), false)
  assert.equal(jobs.starts.length, 0)
})

test('two background jobs can be started on the same adapter at once', async t => {
  const connection = fakeConnection()
  let started = 0
  connection
    .on('game_python_start', () => ok({
      run_id: `run-${++started}`, status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', args => ok(readPayload({
      runId: args.run_id, eof: true, status: 'ok',
    })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const first = await mounted.tool.execute(
    { code: 'first()', run_in_background: true }, execution())
  const second = await mounted.tool.execute(
    { code: 'second()', run_in_background: true }, execution())
  assert.notEqual(first.jobId, second.jobId)
  const firstOutcome = await jobs.records.get(first.jobId).hooks.done
  const secondOutcome = await jobs.records.get(second.jobId).hooks.done
  assert.equal(firstOutcome.status, 'completed')
  assert.equal(secondOutcome.status, 'completed')
  assert.deepEqual(connection.calls
    .filter(call => call.name === 'game_python_read')
    .map(call => call.args.run_id)
    .sort(), ['run-1', 'run-2'])
})

test('a missing agent and a missing job registry are reported without touching MCP', async t => {
  const mounted = mountTool()
  t.after(() => mounted.dispose())
  await assert.rejects(
    mounted.tool.execute({ code: 'x' }, execution({ agent: undefined })),
    /requires an agent session/)
  assert.equal(mounted.connection.calls.length, 0)
  assert.equal(mounted.jobs.starts.length, 0)

  const withoutJobs = mountTool({ jobs: undefined })
  assert.equal(withoutJobs.tool, undefined)
  assert.equal(withoutJobs.registered.size, 0)
  assert.equal(withoutJobs.errors.length, 1)
  assert.match(withoutJobs.errors[0], /ctx\.jobs/)
})

test('labels fall back to the file or the first non-empty code line and truncate at 120 characters', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => ok(readPayload({ eof: true, status: 'ok' })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const start = async args => {
    const result = await mounted.tool.execute(
      { ...args, run_in_background: true }, execution())
    const record = jobs.records.get(result.jobId)
    await record.hooks.done
    return jobs.starts.at(-1).label
  }

  assert.equal(await start({ file: 'helpers/observe.py' }), 'helpers/observe.py')
  assert.equal(await start({ code: '\n   \n  print(1)  \nprint(2)' }), 'print(1)')
  assert.equal(await start({ code: 'x', description: 'observe units' }), 'observe units')
  const long = await start({ code: 'x'.repeat(150) })
  assert.equal(long.length, 120)
  assert.equal(long, 'x'.repeat(120))
})

test('exclusive passes through and foreground timeout defaults and bounds apply', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => ok(readPayload({ eof: true, status: 'ok' })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  await mounted.tool.execute(
    { code: 'a()', exclusive: true, timeout_s: 2 }, execution())
  const first = connection.calls.find(call => call.name === 'game_python_start')
  assert.equal(first.args.exclusive, true)
  assert.equal(jobs.waits[0].timeoutMs, 2000)

  await mounted.tool.execute({ code: 'b()' }, execution())
  const starts = connection.calls.filter(call => call.name === 'game_python_start')
  assert.equal(starts[1].args.exclusive, false)
  assert.equal(jobs.waits[1].timeoutMs, 120000)

  await mounted.tool.execute({ code: 'c()', timeout_s: 900 }, execution())
  assert.equal(jobs.waits[2].timeoutMs, 600000)

  await assert.rejects(
    mounted.tool.execute({ code: 'd()', timeout_s: 0 }, execution()),
    /invalid timeout_s/)
  await assert.rejects(
    mounted.tool.execute({}, execution()),
    /exactly one of code or file/)
})

test('a read control error fails the job without retrying and a transient call error retries', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_read', () => failed('run_unknown: run disappeared'))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  const controlResult = await mounted.tool.execute(
    { code: 'unknown()', run_in_background: true }, execution())
  const controlRecord = jobs.records.get(controlResult.jobId)
  const controlOutcome = await controlRecord.hooks.done
  assert.equal(controlOutcome.status, 'failed')
  assert.match(controlOutcome.detail, /run_unknown/)
  assert.equal(connection.calls.filter(call => call.name === 'game_python_read').length, 1)

  let reads = 0
  connection
    .on('game_python_read', () => {
      reads += 1
      if (reads === 1) throw new Error('connection reset')
      return ok(readPayload({ eof: true, status: 'ok' }))
    })
  const transientResult = await mounted.tool.execute(
    { code: 'retry()', run_in_background: true }, execution())
  const transientRecord = jobs.records.get(transientResult.jobId)
  const transientOutcome = await transientRecord.hooks.done
  assert.equal(transientOutcome.status, 'completed')
  assert.equal(reads, 2)
})

test('a job registration failure cancels the already started run', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_cancel', args => ok({
      run_id: args.run_id, outcome: 'cancellation-requested', status: 'running',
    }))
  const jobs = fakeJobs()
  jobs.start = () => { throw new Error('job quota exhausted') }
  const mounted = mountTool({ connection, jobs })
  t.after(() => mounted.dispose())

  await assert.rejects(
    mounted.tool.execute({ code: 'x()' }, execution()),
    /job quota exhausted/)
  const cancelCall = connection.calls.find(call => call.name === 'game_python_cancel')
  assert.ok(cancelCall)
  assert.equal(cancelCall.kind, 'callAs')
  assert.deepEqual(cancelCall.args, {
    run_id: 'run-1', reason: 'game_python job registration failed',
  })
})

test('plugin teardown stops polling, cancels the remote run and settles done', async t => {
  const connection = fakeConnection()
  connection
    .on('game_python_start', () => ok({
      run_id: 'run-1', status: 'running', workspace: '/ws',
    }))
    .on('game_python_cancel', args => ok({
      run_id: args.run_id, outcome: 'cancellation-requested', status: 'running',
    }))
    .on('game_python_read', () => ok(readPayload({ eof: false, status: 'running' })))
  const jobs = fakeJobs()
  const mounted = mountTool({ connection, jobs })

  const result = await mounted.tool.execute(
    { code: 'poll()', run_in_background: true }, execution())
  const record = jobs.records.get(result.jobId)
  mounted.dispose()
  const outcome = await record.hooks.done
  assert.equal(outcome.status, 'killed')
  assert.equal(outcome.detail, 'cancelled: plugin teardown')
  assert.ok(connection.calls.some(call => call.name === 'game_python_cancel'
    && call.args.run_id === 'run-1'))
})
