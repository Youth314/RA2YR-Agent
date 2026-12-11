import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'

import { packageRepositoryRoot, resolveAgentRoot } from '../lib/repo-location.js'

test('the linked package resolves the repository that contains scripts/run_mcp.py', () => {
  const root = packageRepositoryRoot()
  assert.equal(existsSync(join(root, 'scripts', 'run_mcp.py')), true)
})

test('an invalid configured cwd falls back to the package repository', () => {
  assert.equal(resolveAgentRoot('/not-a-checkout', undefined, ['scripts/run_mcp.py']),
    packageRepositoryRoot())
})

test('a valid environment root wins over the package repository', () => {
  assert.equal(resolveAgentRoot('/not-a-checkout', packageRepositoryRoot(), ['scripts/run_mcp.py']),
    packageRepositoryRoot())
})

test('custom commands keep their configured cwd without launcher validation', () => {
  assert.equal(resolveAgentRoot('/custom', '/ignored', ['server.js']), '/custom')
})
