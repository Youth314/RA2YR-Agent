import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const dshRoot = process.env.RA2YR_TEST_DSH_ROOT
const plugin = dirname(dirname(fileURLToPath(import.meta.url)))
const options = { skip: !dshRoot && 'run through build.mjs test --dsh-root <checkout>' }
const installed = path => import(pathToFileURL(join(dshRoot, path)).href)

// Resolve real DSH and zod modules without installing dependencies into this plugin.
// Transpile the current source in memory: no lib artifacts or checkout files change.
async function api() {
  const require = createRequire(join(dshRoot, 'package.json'))
  const ts = require('typescript')
  const source = await readFile(join(plugin, 'src/mode-state.ts'), 'utf8')
  let code = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022,
  } }).outputText
  code = code.replaceAll("'@deepseek-ai/dsh-session'", JSON.stringify(pathToFileURL(join(dshRoot, 'packages/core/session/lib/index.js')).href))
    .replaceAll("'@deepseek-ai/dsh-session-persistence'", JSON.stringify(pathToFileURL(join(dshRoot, 'packages/session/session-persistence/lib/index.js')).href))
    .replaceAll("'zod'", JSON.stringify(pathToFileURL(require.resolve('zod')).href))
  const [mode, session, projection, { Context }, persistence] = await Promise.all([
    import(`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`),
    installed('packages/core/session/lib/index.js'),
    installed('packages/session/session-projection/lib/index.js'),
    installed('vendor/cordis/lib/index.js'),
    installed('packages/session/session-persistence-jsonl/lib/index.js'),
  ])
  return { ...mode, ...session, ...projection, Context, persistence }
}

async function fixture(t) {
  const a = await api()
  const scratchParent = resolve(plugin, 'build/tmp')
  await mkdir(scratchParent, { recursive: true })
  const scratch = await mkdtemp(join(scratchParent, 'mode-state-'))
  const contexts = []
  t.after(async () => {
    try {
      for (const ctx of contexts.reverse()) await ctx.fiber.dispose()
    } finally {
      assert.equal(dirname(scratch), scratchParent)
      assert.ok(scratch.startsWith(join(scratchParent, 'mode-state-')))
      await rm(scratch, { recursive: true, force: true })
    }
  })
  async function context() {
    const ctx = new a.Context()
    contexts.push(ctx)
    await ctx.plugin(a.SessionStore)
    await ctx.plugin(a.SessionProjectionRegistry)
    await ctx.plugin(a.persistence, { root: scratch, compression: 'none' })
    ctx.sessionProjections.register(a.modeProjectionDefinition)
    return ctx
  }
  const ctx = await context()
  const header = id => ({ id: a.SessionId(id), version: a.SESSION_FORMAT_VERSION,
    createdAt: 1, cwd: scratch, isSeeded: false, origin: 'subagent', parentSession: a.SessionId('parent'), delegationDepth: 1 })
  return { a, ctx, context, header, scratch }
}

test('native projection folds selected/applied and preserves unknown records', options, async t => {
  const { a, ctx } = await fixture(t)
  const session = ctx.sessions.create(a.SessionId('projection'))
  assert.deepEqual(a.modeState(ctx, session), { selected: 'battle', applied: null })
  assert.deepEqual(ctx.sessionProjections.snapshot(session).values.ra2yrMode,
    { selected: 'battle', applied: null, pending: true })
  a.appendPluginRecord(session, 'plugin:other/selected', { mode: 'review' })
  assert.deepEqual(a.modeState(ctx, session), { selected: 'battle', applied: null })
  a.appendPluginRecord(session, 'plugin:ra2yr-mode/selected', { mode: 'review' })
  assert.equal(ctx.sessionProjections.snapshot(session).values.ra2yrMode.pending, true)
  a.recordAppliedMode(session, 'review')
  assert.deepEqual(ctx.sessionProjections.snapshot(session).values.ra2yrMode,
    { selected: 'review', applied: 'review', pending: false })
  assert.throws(() => a.recordAppliedMode(session, 'invalid'))
  const empty = new a.Context()
  t.after(() => empty.fiber.dispose())
  await empty.plugin(a.SessionStore)
  await empty.plugin(a.SessionProjectionRegistry)
  assert.throws(() => a.modeState(empty, session), /not registered/)
})

test('owned payload validation is strict and unrelated events preserve identity', options, async () => {
  const a = await api()
  const initial = a.modeProjectionDefinition.init()
  const event = (type, data) => ({ type, data, seq: a.SessionSeq(0), time: 1, ignorable: true })
  assert.equal(a.modeProjectionDefinition.apply(initial, event('plugin:other/record', { bad: true })), initial)
  assert.notEqual(a.modeProjectionDefinition.apply(initial, event('plugin:ra2yr-mode/selected', { mode: 'battle' })), initial)
  for (const data of [{ mode: 'unknown' }, { mode: 'review', extra: 1 }, { review: true }, null]) {
    assert.throws(() => a.modeProjectionDefinition.apply(initial, event('plugin:ra2yr-mode/selected', data)))
    assert.throws(() => a.modeProjectionDefinition.apply(initial, event('plugin:ra2yr-mode/applied', data)))
  }
})

test('cold native writer persists v4 plugin records and restores with a new service', options, async t => {
  const { a, ctx, context, header } = await fixture(t)
  const id = a.SessionId('cold-child')
  const create = await ctx.sessionPersistence.create(header(id))
  await create.flush()
  await create.close()
  const result = await a.selectMode(ctx, id, 'review')
  assert.deepEqual(result, { cold: true, seq: 1 })
  assert.equal(ctx.sessions.get(id), undefined)
  // A new service instance exercises the real physical-format reader, not a local buffer.
  const reopened = await context()
  const handle = await reopened.sessionPersistence.open(id, 'read')
  try {
    const { events, eventState } = await handle.read()
    assert.equal(events.length, 2)
    assert.equal(events[0].type, 'session/end-seed')
    assert.deepEqual(events[0].data, {})
    assert.equal(events[1].type, 'plugin:ra2yr-mode/selected')
    assert.equal(events[1].ignorable, true)
    assert.deepEqual(events[1].data, { mode: 'review' })
    const restored = a.Session.fromRestore(id, events, handle.header, handle.inheritedEventCount,
      eventState, reopened.sessions.messageProjections)
    assert.deepEqual(a.modeState(reopened, restored), { selected: 'review', applied: null })
    assert.equal(handle.header.origin, 'subagent')
    assert.equal(handle.header.parentSession, 'parent')
  } finally { await handle.close() }
  const next = await a.selectMode(ctx, id, 'battle')
  assert.equal(next.seq, 3)
})

test('busy live child appends inside its turn without agent resume or ownership changes', options, async t => {
  const { a, ctx, header } = await fixture(t)
  const id = a.SessionId('busy-child')
  const session = ctx.sessions.create(id, { meta: header(id) })
  const writer = await ctx.sessionPersistence.create(session.header)
  t.after(() => writer.close())
  // Real Session and persistence, with an explicitly active turn; no Agent service
  // is mounted, so any resume/adoption dependency would fail this contract.
  session.append('turn/start', { turn: 1 })
  const result = await a.selectMode(ctx, id, 'review')
  assert.deepEqual(result, { cold: false, seq: 1 })
  assert.equal(ctx.sessions.get(id), session)
  assert.equal(session.header.origin, 'subagent')
  assert.equal(session.header.parentSession, 'parent')
  assert.deepEqual(a.modeState(ctx, session), { selected: 'review', applied: null })
  const { events } = await writer.read()
  assert.equal(events[0].type, 'turn/start')
  assert.equal(events[1].type, 'plugin:ra2yr-mode/selected')
})

test('native cold writer conflict refuses without stealing the owner lease', options, async t => {
  const { a, ctx, header } = await fixture(t)
  const id = a.SessionId('leased-child')
  const owner = await ctx.sessionPersistence.create(header(id))
  await owner.flush()
  try {
    await assert.rejects(a.selectMode(ctx, id, 'review'), /owned|ownership|writer/i)
    assert.equal((await owner.read()).events.length, 0)
  } finally { await owner.close() }
  assert.equal((await a.selectMode(ctx, id, 'review')).seq, 1)
})

test('cold flush failure does not acknowledge and always closes its real handle', options, async t => {
  const { a, ctx, header } = await fixture(t)
  const id = a.SessionId('flush-failure')
  const creator = await ctx.sessionPersistence.create(header(id))
  await creator.flush()
  await creator.close()
  let closed = false
  const boundary = {
    sessions: ctx.sessions,
    sessionPersistence: {
      async open(...args) {
        const handle = await ctx.sessionPersistence.open(...args)
        return {
          header: handle.header,
          inheritedEventCount: handle.inheritedEventCount,
          read: (...input) => handle.read(...input),
          append: (...input) => handle.append(...input),
          flush: async () => { throw new Error('injected durability failure') },
          close: async () => { closed = true; await handle.close() },
        }
      },
    },
  }
  await assert.rejects(a.selectMode(boundary, id, 'review'), /injected durability failure/)
  assert.equal(closed, true)
  const reclaimed = await ctx.sessionPersistence.open(id, 'write')
  await reclaimed.close()
})

test('live missing durability and invalid/aborted inputs never report success', options, async t => {
  const a = await api()
  const ctx = new a.Context()
  t.after(() => ctx.fiber.dispose())
  await ctx.plugin(a.SessionStore)
  await ctx.plugin(a.SessionProjectionRegistry)
  const id = a.SessionId('no-durability')
  const session = ctx.sessions.create(id)
  await assert.rejects(a.selectMode(ctx, id, 'review'), /no Session durability listener/)
  const before = session.seq
  await assert.rejects(a.selectMode(ctx, id, 'other'))
  const aborted = AbortSignal.abort(new Error('cancelled before append'))
  await assert.rejects(a.selectMode(ctx, id, 'battle', aborted), /cancelled before append/)
  assert.equal(session.seq, before)
})

test('cold selection publishes real native control frames without announced lifecycle or Agent', { ...options, timeout: 5000 }, async t => {
  const { a, ctx, context, header } = await fixture(t)
  const { SessionControlController } = await installed('packages/api/session-controller/lib/types/control.js')
  const controller = new SessionControlController(ctx)
  const lifetime = new AbortController()
  const stream = controller.control(lifetime.signal)
  t.after(async () => { lifetime.abort(); await stream.return() })
  const id = a.SessionId('cold-control')
  const writer = await ctx.sessionPersistence.create(header(id))
  await writer.flush()
  await writer.close()
  let created = 0
  let disposed = 0
  const changes = []
  ctx.on('session/created', () => { created += 1 })
  ctx.on('session/disposed', () => { disposed += 1 })
  ctx.sessionProjections.onChanged((session, key, value, seq) => { changes.push({ id: session.id, key, value, seq }) })
  const baseline = (await stream.next()).value
  assert.equal(baseline.type, 'baseline')
  assert.equal(baseline.value.projections[id], undefined)
  const first = await a.selectMode(ctx, id, 'review')
  const firstFrame = (await stream.next()).value
  assert.deepEqual(firstFrame, { type: 'projection', sessionId: id, key: 'ra2yrMode',
    value: { selected: 'review', applied: null, pending: true }, seq: first.seq })
  assert.equal(first.seq, 1)
  assert.equal(ctx.sessions.get(id), undefined)
  assert.equal(created, 0)
  assert.equal(disposed, 0)
  // An identical retry still publishes a newer authoritative projection cut.
  const second = await a.selectMode(ctx, id, 'review')
  const retryFrame = (await stream.next()).value
  assert.equal(second.seq, 3)
  assert.deepEqual(retryFrame, { ...firstFrame, seq: second.seq })
  assert.equal(changes.length, 2)
  assert.equal(created, 0)
  assert.equal(disposed, 0)
  assert.equal(ctx.sessions.list().length, 0)
  const fresh = await context()
  const reader = await fresh.sessionPersistence.open(id, 'read')
  try {
    const { events } = await reader.read()
    assert.deepEqual(events.map(event => [event.seq, event.type]), [
      [0, 'session/end-seed'], [1, 'plugin:ra2yr-mode/selected'],
      [2, 'session/end-seed'], [3, 'plugin:ra2yr-mode/selected'],
    ])
    assert.equal(reader.header.origin, 'subagent')
    assert.equal(reader.header.parentSession, 'parent')
  } finally { await reader.close() }
})

test('existing native seed marker and exact fork cut survive cold publication without duplicate markers', options, async t => {
  const { a, ctx, header } = await fixture(t)
  const id = a.SessionId('seeded-cold')
  const inheritedEventCount = a.SessionLogOffset(1)
  const h = await ctx.sessionPersistence.create({ ...header(id), isSeeded: true }, { inheritedEventCount })
  const prefix = [
    { type: 'plugin:ra2yr-mode/selected', seq: a.SessionSeq(0), time: 1, data: { mode: 'review' }, ignorable: true },
    { type: 'session/end-seed', seq: a.SessionSeq(1), time: 2, data: { inherited: true } },
  ]
  await h.append(prefix)
  await h.flush()
  await h.close()
  const selected = await a.selectMode(ctx, id, 'review')
  assert.deepEqual(selected, { cold: true, seq: 2 })
  const read = await ctx.sessionPersistence.open(id, 'read')
  try {
    const { events, eventState } = await read.read()
    assert.equal(read.inheritedEventCount, inheritedEventCount)
    assert.equal(events.length, 3)
    assert.deepEqual(events.slice(0, 2), prefix)
    const restored = a.Session.fromRestore(id, events, read.header, read.inheritedEventCount, eventState)
    assert.deepEqual(a.modeState(ctx, restored), { selected: 'review', applied: null })
  } finally { await read.close() }
})

test('overlapping cold publication rejects a second selector rather than sharing its writer', { ...options, timeout: 5000 }, async t => {
  const { a, ctx, header } = await fixture(t)
  const id = a.SessionId('overlap')
  const creator = await ctx.sessionPersistence.create(header(id))
  await creator.flush()
  await creator.close()
  const entered = Promise.withResolvers()
  const release = Promise.withResolvers()
  const delayed = {
    sessionPersistence: ctx.sessionPersistence,
    sessions: {
      get: (...args) => ctx.sessions.get(...args),
      prepare: (...args) => ctx.sessions.prepare(...args),
      enter: (...args) => ctx.sessions.enter(...args),
      flush: async session => {
        entered.resolve()
        await release.promise
        return ctx.sessions.flush(session)
      },
    },
  }
  const first = a.selectMode(delayed, id, 'review')
  await entered.promise
  assert.notEqual(ctx.sessions.get(id), undefined)
  try {
    await assert.rejects(a.selectMode(ctx, id, 'battle'), /owned|ownership|writer/i)
  } finally { release.resolve() }
  assert.deepEqual(await first, { cold: true, seq: 1 })
  assert.equal(ctx.sessions.get(id), undefined)
  const read = await ctx.sessionPersistence.open(id, 'read')
  try {
    const { events } = await read.read()
    assert.deepEqual(events.map(event => [event.seq, event.type]), [
      [0, 'session/end-seed'], [1, 'plugin:ra2yr-mode/selected'],
    ])
    assert.deepEqual(events[1].data, { mode: 'review' })
  } finally { await read.close() }
  // Completion releases both the native lease and the temporary lifecycle guard.
  assert.deepEqual(await a.selectMode(ctx, id, 'battle'), { cold: true, seq: 3 })
})
