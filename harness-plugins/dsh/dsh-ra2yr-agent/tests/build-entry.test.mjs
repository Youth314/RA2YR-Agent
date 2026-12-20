import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import test from 'node:test'

const plugin = resolve(dirname(fileURLToPath(import.meta.url)), '..')

function fixture(t) {
  const parent = join(plugin, 'build', 'tmp')
  mkdirSync(parent, { recursive: true })
  const root = mkdtempSync(join(parent, 'build-entry-test-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const target = join(root, 'plugin with spaces')
  const dsh = join(root, 'DSH checkout with spaces')
  mkdirSync(target)
  mkdirSync(join(dsh, 'node_modules', '.bin'), { recursive: true })
  for (const name of ['build.mjs', 'package.json', 'tsconfig.json', 'tsconfig.client.json', 'tsconfig.build.json', 'tsdown.config.mjs']) {
    copyFileSync(join(plugin, name), join(target, name))
  }
  const log = join(root, 'calls.jsonl')
  for (const tool of ['tsc', 'tsdown']) {
    writeFileSync(join(dsh, 'node_modules', '.bin', tool), `#!${process.execPath}
const fs = require('node:fs');
const args = process.argv.slice(2);
const config = ${JSON.stringify(tool)} === 'tsc' ? JSON.parse(fs.readFileSync(args[1], 'utf8')) : null;
fs.appendFileSync(${JSON.stringify(log)}, JSON.stringify({ tool: ${JSON.stringify(tool)}, args, cwd: process.cwd(), config }) + '\\n');
process.exit(Number(process.env.BUILD_ENTRY_TEST_EXIT ?? 0));
`, { mode: 0o755 })
  }
  const environment = { ...process.env }
  // Exercise the standalone CLI, not Node's nested test-worker protocol.
  delete environment.NODE_TEST_CONTEXT
  return {
    target, dsh,
    run: (args, env = {}) => spawnSync(process.execPath, [join(target, 'build.mjs'), ...args], {
      cwd: root, encoding: 'utf8', env: { ...environment, ...env },
    }),
    calls: () => readFileSync(log, 'utf8').trim().split('\n').map(line => JSON.parse(line)),
  }
}

test('requires an explicit checkout and rejects invalid arguments before running tools', t => {
  const f = fixture(t)
  for (const args of [[], ['build'], ['build', '--dsh-root'], ['wat', '--dsh-root', f.dsh],
    ['build', '--dsh-root', f.dsh, '--install']]) {
    const result = f.run(args)
    assert.equal(result.status, 1)
    assert.match(result.stderr, /Usage:/)
  }
  const missing = f.run(['build', '--dsh-root', join(f.dsh, 'missing')])
  assert.equal(missing.status, 1)
  assert.match(missing.stderr, /Missing executable.*no dependencies are installed automatically/)
  assert.equal(existsSync(join(f.target, 'build')), false)
})

test('typecheck rebases all declaration paths to the selected checkout without local node_modules', t => {
  const f = fixture(t)
  const result = f.run(['typecheck', '--dsh-root', f.dsh])
  assert.equal(result.status, 0, result.stderr)
  assert.equal(existsSync(join(f.target, 'node_modules')), false)
  const calls = f.calls()
  assert.deepEqual(calls.map(call => call.tool), ['tsc', 'tsc', 'tsc'])
  for (const call of calls) {
    assert.equal(call.cwd, f.target)
    assert.equal(call.args.at(-1), '--noEmit')
    assert.ok(call.config.extends.startsWith(f.target))
    for (const values of Object.values(call.config.compilerOptions.paths)) {
      for (const path of values) assert.ok(path.startsWith(f.dsh + '/'), path)
    }
    assert.equal(existsSync(call.args[1]), false, 'temporary configs must be removed')
  }
  assert.deepEqual(calls[0].config.compilerOptions.typeRoots, [join(f.dsh, 'node_modules/@types')])
  assert.deepEqual(readdirSync(join(f.target, 'build/tmp')), [])
})

test('build runs checkout tools in order and propagates failure while cleaning scratch files', t => {
  const f = fixture(t)
  const success = f.run(['build', '--dsh-root', f.dsh])
  assert.equal(success.status, 0, success.stderr)
  assert.deepEqual(f.calls().map(call => call.tool), ['tsdown', 'tsc'])
  const failure = f.run(['build', '--dsh-root', f.dsh], { BUILD_ENTRY_TEST_EXIT: '23' })
  assert.equal(failure.status, 23)
  assert.deepEqual(f.calls().map(call => call.tool), ['tsdown', 'tsc', 'tsdown'])
  assert.deepEqual(readdirSync(join(f.target, 'build/tmp')), [])
})

test('test action builds then runs tests without shell glob expansion', t => {
  const f = fixture(t)
  mkdirSync(join(f.target, 'tests'))
  const marker = join(f.target, 'test-executed')
  writeFileSync(join(f.target, 'tests', 'example.test.mjs'),
    `import { writeFileSync } from 'node:fs'; writeFileSync(${JSON.stringify(marker)}, 'executed');\n`)
  const result = f.run(['test', '--dsh-root', f.dsh])
  assert.equal(result.status, 0, result.stderr)
  assert.equal(readFileSync(marker, 'utf8'), 'executed')
  assert.deepEqual(f.calls().map(call => call.tool), ['tsdown', 'tsc'])
})

test('checked-in build configuration contains only checkout-relative resolution paths', async () => {
  for (const name of ['tsconfig.json', 'tsconfig.client.json']) {
    const { compilerOptions } = JSON.parse(readFileSync(join(plugin, name), 'utf8'))
    for (const path of [...Object.values(compilerOptions.paths).flat(), ...(compilerOptions.typeRoots ?? [])]) {
      assert.match(path, /^(vendor|packages|node_modules)\//)
    }
  }
  const clientConfig = JSON.parse(readFileSync(join(plugin, 'tsconfig.client.json'), 'utf8'))
  assert.deepEqual(clientConfig.compilerOptions.paths['@deepseek-ai/dsh-client-ui-primitives/client'], [
    'packages/client/ui-primitives/lib/types/client/index.d.ts',
  ])
  const pkg = JSON.parse(readFileSync(join(plugin, 'package.json'), 'utf8'))
  assert.deepEqual(pkg.scripts, Object.fromEntries(['build', 'typecheck', 'test'].map(name => [name, `node build.mjs ${name}`])))
  assert.equal(pkg.engines?.dsh, '>=0.3.0-rc.4 <0.3.0-rc.5')
  assert.deepEqual(pkg.exports['./game-python'], {
    types: './lib/game-python.d.ts',
    default: './lib/game-python.js',
  })
  assert.ok(pkg.peerDependencies['@deepseek-ai/dsh-jobs'])
  const [{ deps }] = (await import(pathToFileURL(join(plugin, 'tsdown.config.mjs')).href)).default
  for (const specifier of ['@deepseek-ai/dsh-client-ui-primitives', '@deepseek-ai/dsh-client-ui-primitives/client']) {
    assert.ok(deps.neverBundle.includes(specifier), specifier)
    assert.equal(deps.alwaysBundle(specifier), false, specifier)
  }
})
