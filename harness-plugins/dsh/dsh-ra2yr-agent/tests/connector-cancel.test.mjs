import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { test } from 'node:test'

// The abort message is pure; stub the SDK/subprocess imports so the connector
// module can load without a Host or a child process.
const hooks = registerHooks({ resolve(specifier, context, next) {
  const source = specifier === '@deepseek-ai/dsh-subprocess'
    ? 'export const scrubbedParentEnv = () => ({})'
    : specifier === '@modelcontextprotocol/client'
      ? 'export class Client {}; export class StreamableHTTPClientTransport {}'
      : specifier === '@modelcontextprotocol/client/stdio'
        ? 'export class StdioClientTransport {}'
        : specifier === '@modelcontextprotocol/core'
          ? 'export const LoggingMessageNotificationParamsSchema = {}'
          : null
  return source === null ? next(specifier, context)
    : { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true }
} })
const { cancelledMessage } = await import('../lib/connector.js')
hooks.deregister()

test('an aborted call reports the bridge reason instead of [object Object]', () => {
  const controller = new AbortController()
  controller.abort({ kind: 'user' })
  assert.equal(cancelledMessage(controller.signal), 'MCP tool call cancelled (user)')
  assert.equal(cancelledMessage(undefined), 'MCP tool call cancelled')
  assert.equal(cancelledMessage({ aborted: true, reason: 'timeout' }),
    'MCP tool call cancelled', 'a non-object reason keeps the generic message')
})
