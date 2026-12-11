import assert from 'node:assert/strict'
import { test } from 'node:test'

import { DEFAULT_KEPT_SECTIONS, TOOL_SECTIONS, selectSections } from '../lib/sections.js'

const section = name => ({ name, text: `${name} body` })

test('only the named sections survive, in assembly order', () => {
  const assembled = [
    section('harness:identity'),
    section('deployment:persona-prefix'),
    section('codegraph:instructions'),
    section('mcp:github'),
    section('mcp:resource-servers'),
    section('mcp:ra2yr'),
    section('tool:web_search'),
    section('tool:web_fetch'),
  ]
  const kept = [...DEFAULT_KEPT_SECTIONS]
  assert.deepEqual(
    selectSections(assembled, kept).map(entry => entry.name),
    ['harness:identity', 'deployment:persona-prefix', 'mcp:ra2yr',
      'tool:web_search', 'tool:web_fetch'],
  )
})

test('the default list carries every section the mounted tools contribute', () => {
  const names = new Set(DEFAULT_KEPT_SECTIONS)
  for (const name of TOOL_SECTIONS) assert.ok(names.has(name), `missing ${name}`)
  for (const name of ['harness:identity', 'deployment:persona-prefix',
    'deployment:persona-suffix', 'mcp:ra2yr']) {
    assert.ok(names.has(name), `missing ${name}`)
  }
})

test('an empty keep list drops every section', () => {
  assert.deepEqual(selectSections([section('harness:identity')], []), [])
})
