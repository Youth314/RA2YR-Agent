import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { after, afterEach, test } from 'node:test'

const root = process.env.RA2YR_TEST_DSH_ROOT
const options = { skip: !root && 'run through build.mjs test --dsh-root <checkout>' }
const source = readFileSync(new URL('../src/client/index.tsx', import.meta.url), 'utf8')
let runtime

if (root) {
  const dshRequire = createRequire(join(root, 'package.json'))
  // Resolve React from Testing Library's peer seat, not a second React install.
  const reactRequire = createRequire(dshRequire.resolve('@testing-library/react/package.json'))
  const React = reactRequire('react')
  const { JSDOM } = dshRequire('jsdom')
  const dom = new JSDOM('<!doctype html><html><body></body></html>', { url: 'http://unit.invalid/' })
  const globals = { window: dom.window, document: dom.window.document, navigator: dom.window.navigator,
    HTMLElement: dom.window.HTMLElement, Node: dom.window.Node, MutationObserver: dom.window.MutationObserver,
    IS_REACT_ACT_ENVIRONMENT: true }
  const previous = new Map(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
  const testing = reactRequire('@testing-library/react')
  const ts = dshRequire('typescript')
  const file = ts.createSourceFile('index.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const printer = ts.createPrinter()
  const functionSource = name => {
    const node = file.statements.find(value => ts.isFunctionDeclaration(value) && value.name?.text === name)
    assert.ok(node, `actual component ${name} must remain testable`)
    return printer.printNode(ts.EmitHint.Unspecified, node, file)
  }
  const constantSource = name => {
    for (const statement of file.statements) {
      if (!ts.isVariableStatement(statement)) continue
      const node = statement.declarationList.declarations.find(value => value.name.getText(file) === name)
      if (node) return printer.printNode(ts.EmitHint.Unspecified, statement, file)
    }
    assert.fail(`missing actual constant ${name}`)
  }
  const compile = text => {
    const result = ts.transpileModule(text, { compilerOptions: {
      target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX,
    } })
    const module = { exports: {} }
    new Function('require', 'module', 'exports', result.outputText)(reactRequire, module, module.exports)
    return module.exports
  }
  // Extract the actual two components only. Settings editors and their imports
  // are deliberately not duplicated, transpiled or loaded by this UI test.
  const components = compile(`
    import * as React from 'react';
    const { useCallback, useEffect, useState } = React;
    const Button = ({ variant, size, ...props }) => <button {...props} />;
    ${constantSource('GRANT_METHOD')}
    ${functionSource('ReviewModeButton')}
    ${functionSource('ReviewToggle')}
  `)
  const slot = compile(`
    const ReviewToggle = () => null;
    const ConfigSection = () => null;
    ${constantSource('SECTION_ID')}
    ${functionSource('apply')}
  `)
  runtime = { React, ...testing, ReviewToggle: components.ReviewToggle, apply: slot.apply }
  after(() => {
    testing.cleanup()
    dom.window.close()
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  })
}

afterEach(() => { runtime?.cleanup() })

function store(preset = 'ra2yr', projection = { selected: 'battle', applied: 'battle', pending: false }) {
  const values = { agentPreset: preset, ra2yrMode: projection }
  const listeners = new Map()
  const useProjection = key => runtime.React.useSyncExternalStore(listener => {
    const set = listeners.get(key) ?? new Set()
    listeners.set(key, set)
    set.add(listener)
    return () => set.delete(listener)
  }, () => values[key], () => values[key])
  return { useProjection, update(key, value) {
    values[key] = value
    for (const listener of listeners.get(key) ?? []) listener()
  } }
}

function mount({ preset, projection, call, sessionId = 'same-session' } = {}) {
  const state = store(preset, projection)
  const calls = []
  const rpc = { call(...args) { calls.push(args); return call?.(...args) ?? Promise.resolve({ ok: true, value: { cold: false } }) } }
  const props = { sessionId, rpc, useProjection: state.useProjection }
  const view = runtime.render(runtime.React.createElement(runtime.ReviewToggle, props))
  return { state, calls, view, rpc, props }
}

const deferred = () => {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

const flushClick = async button => {
  await runtime.act(async () => { runtime.fireEvent.click(button) })
}

test('same-session projection updates redraw selected/applied modes without any GET or RPC', options, async () => {
  const h = mount()
  assert.equal(runtime.screen.getByRole('button').textContent, '对战')
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'review', applied: 'battle', pending: true }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*下一步生效/)
  assert.match(runtime.screen.getByRole('button').title, /下一步模型请求生效/)
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'review', applied: 'review', pending: false }))
  assert.equal(runtime.screen.getByRole('button').textContent, '复盘')
  assert.equal(h.calls.length, 0)
})

test('only the player preset shows the control; host and standard never do, and a missing mode never guesses', options, async () => {
  const h = mount({ preset: 'standard' })
  assert.equal(runtime.screen.queryByRole('button'), null)
  runtime.act(() => {
    h.state.update('ra2yrMode', undefined)
    h.state.update('agentPreset', 'ra2yr')
  })
  assert.equal(runtime.screen.getByRole('button').textContent, '模式加载中')
  assert.equal(runtime.screen.getByRole('button').disabled, true)
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'review', applied: null, pending: true }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*下一步生效/)
  // The host only manages matches, so the player control is not rendered there.
  runtime.act(() => h.state.update('agentPreset', 'ra2yr-host'))
  assert.equal(runtime.screen.queryByRole('button'), null)
  runtime.act(() => h.state.update('agentPreset', 'ra2yr'))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘/)
  runtime.act(() => h.state.update('agentPreset', 'standard'))
  assert.equal(runtime.screen.queryByRole('button'), null)
  assert.equal(h.calls.length, 0)
})

test('RPC acknowledgement cannot flash a pending target back to an old projection', options, async () => {
  const request = deferred()
  const h = mount({ call: () => request.promise })
  runtime.fireEvent.click(runtime.screen.getByRole('button'))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*保存中/)
  assert.equal(runtime.screen.getByRole('button').disabled, true)
  await runtime.act(async () => request.resolve({ ok: true, value: {
    selected: 'battle', applied: 'battle', pending: false, cold: false,
  } }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*等待确认/)
  assert.doesNotMatch(runtime.screen.getByRole('button').textContent, /保存中/)
  assert.equal(runtime.screen.getByRole('button').disabled, true, 'do not issue a reverse write before confirmation')
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'battle', applied: 'battle', pending: false }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*等待确认/)
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'review', applied: 'battle', pending: true }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*下一步生效/)
  assert.equal(runtime.screen.getByRole('button').disabled, false)
  assert.deepEqual(h.calls, [['/api', 'ra2yr-mode/grant', { sessionId: 'same-session', review: true }]])
})

test('failed writes are caught and retryable rather than permanently disabling the control', options, async () => {
  let attempts = 0
  const h = mount({ call: async () => ++attempts === 1
    ? { ok: false, error: { code: 'denied', message: '拒绝切换' } }
    : { ok: true, value: { cold: false } } })
  await flushClick(runtime.screen.getByRole('button'))
  assert.match(runtime.screen.getByRole('alert').textContent, /拒绝切换/)
  assert.equal(runtime.screen.getByRole('button').disabled, false)
  await flushClick(runtime.screen.getByRole('button'))
  assert.equal(runtime.screen.queryByRole('alert'), null)
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*等待确认/)
  assert.deepEqual(h.calls.map(call => call[2]), [
    { sessionId: 'same-session', review: true }, { sessionId: 'same-session', review: true },
  ])
})

test('thrown transport errors are visible and leave a retryable authoritative selection', options, async () => {
  mount({ call: async () => { throw new Error('transport failed') } })
  await flushClick(runtime.screen.getByRole('button'))
  assert.match(runtime.screen.getByRole('alert').textContent, /transport failed/)
  assert.equal(runtime.screen.getByRole('button').textContent, '对战')
  assert.equal(runtime.screen.getByRole('button').disabled, false)
})

test('cold Sessions receive their projection through the same native push as live ones', options, async () => {
  let h
  h = mount({ call: async () => ({ ok: true, value: { cold: true } }) })
  await flushClick(runtime.screen.getByRole('button'))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*等待确认/)
  // The Host publishes the committed frame; the reply's own fields are not authority.
  runtime.act(() => h.state.update('ra2yrMode', { selected: 'review', applied: 'battle', pending: true }))
  assert.match(runtime.screen.getByRole('button').textContent, /复盘.*下一步生效/)
  assert.equal(h.calls.length, 1)
})

test('session-keyed interaction cannot leak an old rejected request into another Session', options, async () => {
  const request = deferred()
  const h = mount({ call: () => request.promise })
  runtime.fireEvent.click(runtime.screen.getByRole('button'))
  h.view.rerender(runtime.React.createElement(runtime.ReviewToggle, { ...h.props, sessionId: 'another-session' }))
  assert.equal(runtime.screen.getByRole('button').textContent, '对战')
  await runtime.act(async () => request.reject(new Error('old session failed')))
  assert.equal(runtime.screen.queryByRole('alert'), null)
  assert.equal(runtime.screen.getByRole('button').textContent, '对战')
})

test('slot injection uses framework Session props and no mode GET or list subscription', options, async () => {
  assert.doesNotMatch(source, /ra2yr-mode\/state|presetOf|SessionsFace|sessions\?\.list|sessions\.list|refreshProjections/)
  const registrations = []
  const rpc = { call() { assert.fail('rendering a slot must not make a mode request') } }
  runtime.apply({
    slots: { inject(_name, callback) { callback() }, register(options, component) { registrations.push({ options, component }); return () => {} } },
    get(name) { return name === 'connection' ? { rpc } : undefined },
  })
  const mode = registrations.find(row => row.options.id === 'ra2yr-review')
  assert.ok(mode)
  const injected = mode.options.inject('must-not-be-used-as-session-props')
  assert.deepEqual(Object.keys(injected).sort(), ['rpc'], 'standard session props come from the slot itself')
  assert.ok(registrations.some(row => row.options.id === 'ra2yr-config'), 'settings registration stays intact')
})
