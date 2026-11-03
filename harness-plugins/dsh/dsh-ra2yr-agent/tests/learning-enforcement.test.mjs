import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs'
import { createRequire, registerHooks } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { test } from 'node:test'

const dshRoot = process.env.RA2YR_TEST_DSH_ROOT
const plugin = dirname(dirname(fileURLToPath(import.meta.url)))
const installed = path => import(pathToFileURL(join(dshRoot, path)).href)

test('actual include schema composes one replacement provider and role-specific presets',
  { skip: !dshRoot && 'run through build.mjs test --dsh-root <checkout>' }, async () => {
  const { entryListSchema, applyEntryPatches } = await installed('vendor/include/lib/index.js')
  const require = createRequire(join(dshRoot, 'vendor/include/package.json'))
  const { load } = require('js-yaml')
  const base = load(readFileSync(join(dshRoot, 'packages/bundle/base/cordis.patch.yml'), 'utf8'), { schema: entryListSchema })
  const patch = load(readFileSync(join(plugin, 'cordis.patch.yml'), 'utf8'), { schema: entryListSchema })
  const warnings = []
  const rows = applyEntryPatches([], [...base, ...patch], message => warnings.push(message))
  assert.deepEqual(warnings, [])
  assert.equal(rows.find(row => row.id === 'sandbox-policy').disabled, true)
  assert.equal(rows.filter(row => row.name === 'dsh-ra2yr-agent/learning-policy' && !row.disabled).length, 1)

  const pluginsOf = id => rows.find(row => row.id === id).config.plugins
  const player = pluginsOf('preset-ra2yr')
  const host = pluginsOf('preset-ra2yr-host')
  for (const [id, plugins, extensions] of [
    ['preset-ra2yr', player, true], ['preset-ra2yr-host', host, false],
  ]) {
    const tools = plugins.find(row => row.id === 'ra2yr-tools').config
    assert.equal(tools.includeExtensions, extensions)
    assert.ok(tools.tools.length > 0)
    for (const name of ['agent-instructions', 'tool-fs', 'tool-fs-search']) {
      assert.ok(plugins.find(row => row.id === name), `${id} mounts ${name}`)
    }
  }
  // Players read; the host carries every maintenance plugin the mask admits.
  for (const name of ['tool-bash', 'skill-filesystem', 'tool-skill', 'tool-web']) {
    assert.equal(player.find(row => row.id === name), undefined, `player preset must not mount ${name}`)
    assert.ok(host.find(row => row.id === name), `host preset mounts ${name}`)
  }
  assert.ok(player.find(row => row.id === 'ra2yr-subagent-control'))
  assert.ok(host.find(row => row.id === 'ra2yr-host-subagent-control'))
  const web = host.find(row => row.id === 'tool-web').config
  assert.equal(web.search, true)
  assert.equal(web.fetch, true)
})

test('actual DSH fs sandbox permits host learning writes, denies player writes, dev targets and deployment configs',
  { skip: !dshRoot && 'run through build.mjs test --dsh-root <checkout>' }, async t => {
  const { Context } = await installed('vendor/cordis/lib/index.js')
  const { SandboxedFileSystem } = await installed('packages/fs/fs-sandbox/lib/index.js')
  const { FileSystemSkillProvider } = await installed('packages/skill/skill-filesystem/lib/index.js')
  const { Session } = await installed('packages/core/session/lib/index.js')
  const hooks = registerHooks({ resolve(specifier, context, next) {
    const source = { '@deepseek-ai/dsh-sandbox-policy': 'packages/sandbox/sandbox-policy/lib/index.js',
      '@deepseek-ai/cordis': 'vendor/cordis/lib/index.js' }[specifier]
    return source ? { url: pathToFileURL(join(dshRoot, source)).href, shortCircuit: true }
      : next(specifier, context)
  } })
  const { LearningSandboxPolicy } = await import('../lib/learning-policy.js')
  hooks.deregister()
  // Not OS temp: DSH deliberately allows writes in platform temp areas too.
  const scratchParent = join(plugin, 'build', 'tmp')
  mkdirSync(scratchParent, { recursive: true })
  const scratch = mkdtempSync(join(scratchParent, 'learning-enforcement-'))
  t.after(() => {
    assert.equal(dirname(scratch), scratchParent)
    assert.ok(scratch.startsWith(join(scratchParent, 'learning-enforcement-')))
    rmSync(scratch, { recursive: true, force: true })
  })
  const home = join(scratch, 'home'), root = join(home, 'learning'), main = join(scratch, 'main')
  for (const directory of [root, main, join(home, 'config')]) mkdirSync(directory, { recursive: true })
  for (const name of ['.git', 'actions', 'knowledge', 'tests', 'dev', '.agents/skills']) mkdirSync(join(root, name), { recursive: true })
  writeFileSync(join(root, '.ra2yr-learning.json'), '{"schema":1}\n')
  writeFileSync(join(main, 'source.py'), 'main reference')
  writeFileSync(join(home, 'config', 'deployment.json'), 'deployment')
  symlinkSync(main, join(root, 'dev', 'project'), 'dir')
  const skillDirectory = join(main, 'learning-skill')
  mkdirSync(skillDirectory)
  writeFileSync(join(skillDirectory, 'SKILL.md'), '---\nname: ra2yr-learning-action\ndescription: 学习工作区扩展 Action\n---\nOnly learning is writable.\n')
  symlinkSync(skillDirectory, join(root, '.agents/skills/ra2yr-learning-action'), 'dir')
  const previous = process.env.RA2YR_AGENT_HOME
  process.env.RA2YR_AGENT_HOME = home
  t.after(() => { if (previous === undefined) delete process.env.RA2YR_AGENT_HOME; else process.env.RA2YR_AGENT_HOME = previous })
  const ctx = new Context()
  t.after(() => ctx.fiber.dispose())
  // Role comes from the selected preset; no mode records are involved any more.
  ctx.provide('sessionProjections', { register() {}, stateOf: (session, key) =>
    key === 'agentPreset' ? session.preset ?? null : key === 'sandboxMode' ? session.sandboxMode ?? null : null })
  new LearningSandboxPolicy(ctx, { mode: 'workspace-write', workspaceRoot: main })
  new SandboxedFileSystem(ctx, { cwd: root, diffBasisMaxBytes: 1024 * 1024 })
  const session = (id, preset) => {
    const created = Session.create(id, undefined, {
      version: 4, id, createdAt: Date.now(), cwd: main, isSeeded: false,
    })
    created.preset = preset
    return created
  }
  const host = session('enforcement-host', 'ra2yr-host')
  const player = session('enforcement-player', 'ra2yr')
  // Call through Cordis service views, not just the constructed object.
  const hostPolicy = ctx.sandboxPolicy.resolve({ session: host })
  assert.equal(hostPolicy.workspaceRoot, root)
  assert.equal(hostPolicy.mode, 'workspace-write')
  assert.equal(ctx.sandboxPolicy.resolve({ session: host, mode: 'danger-full-access' }).mode,
    'workspace-write', 'an approved danger request is capped at the learning root')

  const learningFile = await ctx.fs.resolve('knowledge/new.md')
  await ctx.fs.writeText(learningFile, 'learning', undefined, undefined, hostPolicy)
  assert.equal(readFileSync(join(root, 'knowledge/new.md'), 'utf8'), 'learning')
  const dev = await ctx.fs.resolve('dev/project/source.py')
  assert.equal(await ctx.fs.readText(dev), 'main reference')
  assert.equal(ctx.fs.processPath(dev), join(main, 'source.py'))
  const denied = error => error.code === 'FS_SANDBOX_DENIED'
  await assert.rejects(ctx.fs.writeText(dev, 'forbidden', undefined, undefined, hostPolicy), denied)
  await assert.rejects(ctx.fs.editText(dev, { oldString: 'main', newString: 'bad', replaceAll: false },
    undefined, undefined, hostPolicy), denied)
  const config = await ctx.fs.resolve(join(home, 'config', 'deployment.json'))
  await assert.rejects(ctx.fs.writeText(config, 'forbidden', undefined, undefined, hostPolicy), denied)
  assert.equal(readFileSync(join(main, 'source.py'), 'utf8'), 'main reference')
  assert.equal(readFileSync(join(home, 'config', 'deployment.json'), 'utf8'), 'deployment')

  // A player is read-only even for an explicit escalation request.
  const playerPolicy = ctx.sandboxPolicy.resolve({ session: player })
  assert.equal(playerPolicy.workspaceRoot, root)
  assert.equal(playerPolicy.mode, 'read-only')
  assert.equal(ctx.sandboxPolicy.resolve({ session: player, mode: 'danger-full-access' }).mode, 'read-only')
  await assert.rejects(ctx.fs.writeText(learningFile, 'player', undefined, undefined, playerPolicy), denied)
  assert.equal(readFileSync(join(root, 'knowledge/new.md'), 'utf8'), 'learning')

  const control = new AbortController()
  const skills = new FileSystemSkillProvider(ctx, { invalidate() {}, signal: control.signal }, {
    watch: false, dshHome: join(scratch, 'no-dsh-home'), agentsHome: join(scratch, 'no-agents-home'),
  })
  t.after(() => skills.dispose())
  const snapshot = await skills.list({ cwd: root })
  const candidates = Array.isArray(snapshot) ? snapshot : snapshot.candidates
  const skill = candidates.find(candidate => candidate.name === 'ra2yr-learning-action')
  assert.ok(skill, 'effective learning cwd discovers symlinked .agents skill through actual ctx.fs')
  assert.equal((await skills.get(skill, { cwd: root })).content, 'Only learning is writable.')
})

test('real Loader/Include inherits original raw deployment config and fails closed',
  { skip: !dshRoot && 'requires real DSH checkout' }, async t => {
  const { Context } = await installed('vendor/cordis/lib/index.js')
  const { Loader } = await installed('vendor/loader/lib/index.js')
  const { Include, entryListSchema, applyEntryPatches } = await installed('vendor/include/lib/index.js')
  const { SandboxPolicyService } = await installed('packages/sandbox/sandbox-policy/lib/index.js')
  const hooks = registerHooks({ resolve(specifier, context, next) {
    const source = { '@deepseek-ai/dsh-sandbox-policy': 'packages/sandbox/sandbox-policy/lib/index.js',
      '@deepseek-ai/cordis': 'vendor/cordis/lib/index.js' }[specifier]
    return source ? { url: pathToFileURL(join(dshRoot, source)).href, shortCircuit: true } : next(specifier, context)
  } })
  const { default: DeploymentPolicy } = await import('../lib/learning-policy.js')
  hooks.deregister()
  const require = createRequire(join(dshRoot, 'vendor/include/package.json'))
  const { load } = require('js-yaml')
  const patch = load(readFileSync(join(plugin, 'cordis.patch.yml'), 'utf8'), { schema: entryListSchema })
  const policyPatch = [patch[0], { insert: patch[1].insert.filter(row => row.id === 'ra2yr-learning-policy') }]
  const scratchParent = join(plugin, 'build', 'tmp')
  mkdirSync(scratchParent, { recursive: true })
  const scratch = mkdtempSync(join(scratchParent, 'learning-loader-'))
  t.after(() => {
    assert.equal(dirname(scratch), scratchParent)
    assert.ok(scratch.startsWith(join(scratchParent, 'learning-loader-')))
    rmSync(scratch, { recursive: true, force: true })
  })
  const home = join(scratch, 'home'), root = join(home, 'learning')
  mkdirSync(root, { recursive: true })
  for (const name of ['.git', 'actions', 'knowledge', 'tests']) mkdirSync(join(root, name))
  writeFileSync(join(root, '.ra2yr-learning.json'), '{"schema":1}\n')
  const previous = process.env.RA2YR_AGENT_HOME
  process.env.RA2YR_AGENT_HOME = home
  t.after(() => { if (previous === undefined) delete process.env.RA2YR_AGENT_HOME; else process.env.RA2YR_AGENT_HOME = previous })

  async function mount(source, patches = policyPatch) {
    const filename = join(scratch, `fixture-${Math.random()}.yml`)
    writeFileSync(filename, source)
    const ctx = new Context()
    // No Host, HOME or app boot: only real Cordis lifecycle and a projection
    // read contract. The preset names the role; the session override names the
    // standing sandbox mode.
    ctx.provide('sessionProjections', { register() {}, stateOf: (session, key) =>
      key === 'agentPreset' ? session.preset ?? null : session.override ?? null })
    const loaderFiber = ctx.plugin(Loader, { baseUrl: pathToFileURL(scratch + '/').href })
    await loaderFiber
    ctx.loader.builtins.include = Include
    ctx.loader.builtins.learning = DeploymentPolicy
    // The composed row name stays unchanged; only fixture module importing uses a builtin.
    const actualImport = ctx.loader.import.bind(ctx.loader)
    ctx.loader.import = (name, ...args) => name === 'dsh-ra2yr-agent/learning-policy'
      ? DeploymentPolicy : actualImport(name, ...args)
    await ctx.loader.root.update([{ id: 'include', name: 'cordis:include', config: { path: filename, patches } }])
    await ctx.loader.await()
    return ctx
  }

  for (const config of [
    '    mode: read-only\n    workspaceRoot: /original-read-root',
    '    mode: workspace-write\n    workspaceRoot: /custom-write-root',
    '    mode: !!js "\'danger-full-access\'"\n    workspaceRoot: !!js "\'/expression-root\'"',
    '{}',
  ]) {
    const source = '- id: sandbox-policy\n  name: "@deepseek-ai/dsh-sandbox-policy"\n  config:'
      + (config === '{}' ? ' {}\n' : '\n' + config + '\n')
    const raw = load(source, { schema: entryListSchema })
    const warnings = []
    const rows = applyEntryPatches(raw, policyPatch, message => warnings.push(message))
    assert.deepEqual(warnings, [])
    assert.equal(rows[0].name, '@deepseek-ai/dsh-sandbox-policy')
    assert.equal(rows[0].disabled, true)
    assert.equal(Object.hasOwn(rows[1], 'config'), false)
    const ctx = await mount(source)
    try {
      assert.ok(ctx.sandboxPolicy, `replacement activates in real Include subtree: ${ctx.logger.buffer.map(row => String(row.args[0]?.stack ?? row.args[0])).join('\n')}`)
      const original = [...ctx.loader.entries()].find(entry => entry.options.id === 'sandbox-policy')
      assert.deepEqual(original.options.config, raw[0].config, 'disabled row keeps raw expression nodes')
      const expectedMode = config === '{}' ? 'read-only' : config.includes('!!js') ? 'danger-full-access'
        : config.includes('mode: read-only') ? 'read-only' : 'workspace-write'
      const expectedRoot = config === '{}' ? process.cwd() : config.includes('!!js') ? '/expression-root'
        : config.includes('read-only') ? '/original-read-root' : '/custom-write-root'
      const nativeCtx = new Context()
      nativeCtx.provide('sessionProjections', { register() {}, stateOf: (session, key) =>
        key === 'sandboxMode' ? session.override ?? null : null })
      new SandboxPolicyService(nativeCtx, { mode: expectedMode, workspaceRoot: expectedRoot })
      try {
        // Non-room sessions keep the deployment/base policy untouched.
        for (const request of [{}, { mode: 'danger-full-access' }, ...['standard', 'other', undefined].flatMap(preset =>
          [undefined, '/session-root'].flatMap(cwd => [undefined, 'read-only', 'danger-full-access'].map(override => ({
            session: { id: 'other', preset, override, header: { cwd } },
          }))))]) {
          assert.deepEqual(ctx.sandboxPolicy.resolve(request), nativeCtx.sandboxPolicy.resolve(request))
        }
      } finally { await nativeCtx.fiber.dispose() }
      assert.deepEqual(ctx.sandboxPolicy.resolve(), { mode: expectedMode, workspaceRoot: expectedRoot })

      // Independent service views read the same role ids and the same learning
      // root. A player is always read-only; the host is writable only while
      // neither the approved request nor the standing override is read-only.
      const consumer = ctx.extend()
      for (const [playerPreset, hostPreset] of [['ra2yr', 'ra2yr-host'], ['custom-player', 'custom-host']]) {
        ctx.sandboxPolicy.setRoleIds(playerPreset, hostPreset)
        for (const [preset, role] of [[playerPreset, 'player'], [hostPreset, 'host']]) {
          const escalated = { id: preset, preset, override: 'danger-full-access', header: { cwd: '/main-project' } }
          const writable = consumer.sandboxPolicy.resolve({ session: escalated, mode: 'danger-full-access' })
          assert.equal(writable.workspaceRoot, root)
          assert.equal(writable.mode, role === 'host' ? 'workspace-write' : 'read-only')

          const standing = { id: preset, preset, override: 'read-only', header: { cwd: '/main-project' } }
          const capped = consumer.sandboxPolicy.resolve({ session: standing })
          assert.equal(capped.workspaceRoot, root)
          assert.equal(capped.mode, 'read-only')
          // A read-only approved request stays read-only for the host too.
          assert.equal(consumer.sandboxPolicy.resolve({ session: standing, mode: 'read-only' }).mode, 'read-only')
        }
      }
      const other = { id: 'custom-player', preset: 'custom-player', header: { cwd: '/main-project' } }
      // The last role binding above owns these ids, so a non-room preset name
      // resolves through the base policy unchanged.
      const unrelated = { id: 'other', preset: 'standard', header: { cwd: '/main-project' } }
      assert.deepEqual(ctx.sandboxPolicy.resolve({ session: unrelated, mode: 'danger-full-access' }),
        { mode: 'danger-full-access', workspaceRoot: '/main-project', sessionId: 'other' })
      assert.equal(ctx.sandboxPolicy.resolve({ session: other }).mode, 'read-only',
        'custom-player is the last bound player id')
    } finally { await ctx.fiber.dispose() }
  }
  for (const source of [
    '[]\n',
    '- id: sandbox-policy\n  name: "@deepseek-ai/dsh-sandbox-policy"\n  config:\n    mode: invalid\n',
    '- id: sandbox-policy\n  name: "@deepseek-ai/dsh-sandbox-policy"\n  config:\n    mode: !!js (() => { throw new Error("invalid expression") })()\n',
  ]) {
    const ctx = await mount(source)
    try { assert.equal(ctx.sandboxPolicy, undefined, 'invalid/missing original must not install a default provider') }
    finally { await ctx.fiber.dispose() }
  }
})
