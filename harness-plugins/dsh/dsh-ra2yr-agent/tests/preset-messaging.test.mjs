import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const patch = readFileSync(new URL('../cordis.patch.yml', import.meta.url), 'utf8')

const presetBlock = id => {
  const marker = `    - id: ${id}\n`
  const start = patch.indexOf(marker)
  assert.notEqual(start, -1, `missing preset row ${id}`)
  const next = patch.indexOf('\n    - id: ', start + marker.length)
  return patch.slice(start, next < 0 ? undefined : next)
}

for (const preset of ['preset-ra2yr', 'preset-ra2yr-host']) {
  test(`${preset} mounts DSH subagent control tools in its own scope`, () => {
    const block = presetBlock(preset)
    assert.match(block, /^\s+name: '@deepseek-ai\/dsh-tool-subagent-control'$/m)
  })
}
