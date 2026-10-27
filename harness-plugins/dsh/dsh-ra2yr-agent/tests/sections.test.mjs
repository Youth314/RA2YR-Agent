import assert from 'node:assert/strict'
import { test } from 'node:test'

import { DEFAULT_KEPT_SECTIONS, selectSections } from '../lib/sections.js'

const section = name => ({ name, text: `${name} body` })

test('only the named sections survive, in assembly order', () => {
  const assembled = [
    section('harness:identity'),
    section('deployment:persona-prefix'),
    section('codegraph:instructions'),
    section('mcp:github'),
    section('mcp:resource-servers'),
    section('mcp:ra2yr'),
  ]
  const kept = [...DEFAULT_KEPT_SECTIONS, 'mcp:ra2yr']
  assert.deepEqual(
    selectSections(assembled, kept).map(entry => entry.name),
    ['harness:identity', 'deployment:persona-prefix', 'mcp:ra2yr'],
  )
})

test('the default list keeps the harness identity and the persona pair only', () => {
  const assembled = [
    section('harness:identity'),
    section('deployment:persona-prefix'),
    section('deployment:persona-suffix'),
    section('deliverables:file-references'),
  ]
  assert.deepEqual(
    selectSections(assembled, DEFAULT_KEPT_SECTIONS).map(entry => entry.name),
    ['harness:identity', 'deployment:persona-prefix', 'deployment:persona-suffix'],
  )
})

test('an empty allow list drops every section instead of throwing', () => {
  assert.deepEqual(selectSections([section('harness:identity')], []), [])
})

test('kept entries keep their own objects', () => {
  const identity = section('harness:identity')
  const [kept] = selectSections([identity], ['harness:identity'])
  assert.equal(kept, identity)
})
