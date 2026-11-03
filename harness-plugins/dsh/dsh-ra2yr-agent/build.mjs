// Build against an explicitly selected, already installed/built DSH checkout.
// Config paths/typeRoots are checkout-relative; generated configs never alter it.
import { accessSync, constants, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const plugin = dirname(fileURLToPath(import.meta.url))
const usage = 'Usage: node build.mjs <build|typecheck|test> --dsh-root <installed DSH checkout>'

function run(command, args, env = process.env) {
  const result = spawnSync(command, args, { cwd: plugin, stdio: 'inherit', env })
  if (result.error) throw result.error
  if (result.status !== 0) {
    const error = new Error(`${command} failed (${result.signal ?? result.status})`)
    error.exitCode = result.status ?? 1
    throw error
  }
}

function main() {
  const [action, flag, root, ...extra] = process.argv.slice(2)
  if (!['build', 'typecheck', 'test'].includes(action) || flag !== '--dsh-root'
      || !root || root.startsWith('--') || extra.length) throw new Error(usage)
  const dshRoot = resolve(root)
  const tools = Object.fromEntries(['tsc', 'tsdown'].map(name => {
    const path = join(dshRoot, 'node_modules', '.bin', name)
    try { accessSync(path, constants.X_OK) } catch {
      throw new Error(`Missing executable ${path}; supply an installed DSH checkout (no dependencies are installed automatically)`)
    }
    return [name, path]
  }))
  const config = name => JSON.parse(readFileSync(join(plugin, name), 'utf8'))
  const options = name => {
    const { paths = {}, typeRoots } = config(name).compilerOptions
    return {
      paths: Object.fromEntries(Object.entries(paths).map(([key, values]) =>
        [key, values.map(value => resolve(dshRoot, value))])),
      ...(typeRoots ? { typeRoots: typeRoots.map(value => resolve(dshRoot, value)) } : {}),
    }
  }
  // Keep scratch files under this package, not the system temporary directory.
  const scratchParent = join(plugin, 'build', 'tmp')
  mkdirSync(scratchParent, { recursive: true })
  const scratch = mkdtempSync(join(scratchParent, 'dsh-config-'))
  try {
    const temporaryConfig = (name, base = name) => {
      const target = join(scratch, name)
      writeFileSync(target, JSON.stringify({
        extends: join(plugin, name), compilerOptions: options(base),
      }))
      return target
    }
    const server = temporaryConfig('tsconfig.json')
    const client = temporaryConfig('tsconfig.client.json')
    const build = temporaryConfig('tsconfig.build.json', 'tsconfig.json')
    if (action === 'typecheck') {
      for (const path of [server, client, build]) run(tools.tsc, ['-p', path, '--noEmit'])
    } else {
      run(tools.tsdown, ['--config', join(plugin, 'tsdown.config.mjs')])
      run(tools.tsc, ['-p', build])
      if (action === 'test') {
        const tests = readdirSync(join(plugin, 'tests')).filter(name => name.endsWith('.test.mjs'))
        run(process.execPath, ['--test', ...tests.map(name => join(plugin, 'tests', name))],
          { ...process.env, RA2YR_TEST_DSH_ROOT: dshRoot })
      }
    }
  } finally {
    // mkdtemp created this exact directory; never clean unrelated build outputs.
    rmSync(scratch, { recursive: true, force: true })
  }
}

try { main() } catch (error) {
  console.error(error.message)
  process.exitCode = error.exitCode ?? 1
}
