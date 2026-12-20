import assert from 'node:assert/strict'
import { test } from 'node:test'

import { DEFAULT_KEPT_SECTIONS, TOOL_SECTIONS, selectSections } from '../lib/sections.js'

const section = (name, extra = {}) => ({ name, text: `${name} body`, ...extra })

test('excluded active sections are withdrawn with empty text in assembly order', () => {
  const assembled = [
    section('harness:identity', { order: 1 }),
    section('deployment:persona-prefix', { order: 2 }),
    section('codegraph:instructions', { order: 3 }),
    section('mcp:github', { order: 4 }),
    section('mcp:resource-servers', { order: 5 }),
    section('mcp:ra2yr', { order: 6 }),
    section('tool:web_search', { order: 7 }),
    section('tool:web_fetch', { order: 8 }),
  ]
  const kept = [...DEFAULT_KEPT_SECTIONS]
  const selected = selectSections(assembled, kept)
  assert.equal(selected.length, assembled.length)
  assert.deepEqual(selected.map(entry => entry.name), assembled.map(entry => entry.name))
  assert.deepEqual(selected.map(entry => entry.order), assembled.map(entry => entry.order))
  assert.deepEqual(selected.map(entry => entry.text), [
    'harness:identity body',
    'deployment:persona-prefix body',
    '',
    '',
    '',
    'mcp:ra2yr body',
    'tool:web_search body',
    'tool:web_fetch body',
  ])
  for (const index of [0, 1, 5, 6, 7]) assert.equal(selected[index], assembled[index])
  for (const index of [2, 3, 4]) {
    assert.notEqual(selected[index], assembled[index])
    assert.equal(selected[index].name, assembled[index].name)
  }
})

test('the default list carries every section the mounted tools contribute', () => {
  const names = new Set(DEFAULT_KEPT_SECTIONS)
  for (const name of TOOL_SECTIONS) assert.ok(names.has(name), `missing ${name}`)
  for (const name of ['harness:identity', 'deployment:persona-prefix',
    'deployment:persona-suffix', 'mcp:ra2yr']) {
    assert.ok(names.has(name), `missing ${name}`)
  }
})

test('retirement notices are preserved even when their name is not kept', () => {
  const retirement = section('codegraph:instructions',
    { retire: true, text: 'The codegraph guidance no longer applies.' })
  const active = section('mcp:github')
  const selected = selectSections([retirement, active], [])
  assert.equal(selected.length, 2)
  assert.equal(selected[0], retirement)
  assert.equal(selected[0].text, 'The codegraph guidance no longer applies.')
  assert.equal(selected[1].text, '')
})

test('complete sections are preserved for assembly to restore', () => {
  const complete = section('deployment:persona-prefix', { complete: true })
  const selected = selectSections([complete, section('mcp:github')], [])
  assert.equal(selected[0], complete)
  assert.equal(selected[0].text, 'deployment:persona-prefix body')
  assert.equal(selected[1].text, '')
})

test('an empty keep list withdraws every active section but keeps the array shape', () => {
  const assembled = [section('a'), section('b'), section('c', { retire: true })]
  const selected = selectSections(assembled, [])
  assert.equal(selected.length, 3)
  assert.deepEqual(selected.map(entry => entry.text), ['', '', 'c body'])
  assert.equal(selected[2], assembled[2])
})
