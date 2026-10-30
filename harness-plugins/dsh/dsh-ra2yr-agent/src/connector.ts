/**
 * One MCP connection, owned by the profile-root row.
 *
 * The stock bridge keeps its SDK client private and drops
 * `notifications/message`, so this module opens its own connection. It does not
 * register tools: a preset row publishes the subset that preset is allowed to
 * see, which is what lets two presets share one child process.
 *
 * @module dsh-ra2yr-agent/connector
 */

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { scrubbedParentEnv } from '@deepseek-ai/dsh-subprocess'
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client'
import type { CallToolResult, Tool, Transport } from '@modelcontextprotocol/client'
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio'
import { LoggingMessageNotificationParamsSchema } from '@modelcontextprotocol/core'
import type { Config } from './config.ts'

/** Metadata key the server reads the calling session from. */
export const CLIENT_META = 'ra2yr/client'

/** Build the transport selected by config. */
function createTransport(config: Config): Transport {
  if (config.transport === 'streamable-http') {
    return new StreamableHTTPClientTransport(new URL(config.url), {
      requestInit: { headers: config.headers },
    })
  }
  return new StdioClientTransport({
    command: config.command,
    args: config.args,
    cwd: config.cwd,
    env: { ...scrubbedParentEnv(), ...config.env },
    // The child's traceback is the only explanation a transport death has.
    stderr: 'pipe',
  })
}

/**
 * Forward a child's stderr, keeping the last lines for the death message.
 *
 * A stdio MCP server reports a crash only on stderr; without a listener the
 * traceback disappears with the pipe and the Host just sees its tools vanish.
 * @param serverName - server whose lines these are.
 * @returns the attach and report actions.
 */
function createStderrTail(serverName: string): {
  attach(stream: { on(event: 'data', handler: (chunk: Buffer | string) => void): unknown
    on(event: 'error', handler: () => void): unknown } | null | undefined): void
  report(headline: string): void
} {
  const lines: string[] = []
  return {
    attach(stream) {
      stream?.on('data', (chunk: Buffer | string) => {
        for (const line of String(chunk).split(/\r?\n/)) {
          if (line.trim() === '') continue
          process.stderr.write(`[${serverName}] ${line}\n`)
          lines.push(line)
          if (lines.length > 20) lines.shift()
        }
      })
      stream?.on('error', () => {})
    },
    report(headline) {
      const detail = lines.length === 0 ? '' : `\n${lines.join('\n')}`
      process.stderr.write(`dsh-ra2yr-agent: ${headline}${detail}\n`)
    },
  }
}

/** A connected server: its description, its tools and the call path. */
export interface OpenedConnection {
  /** Instructions the server published, already framed for the system prompt. */
  readonly instructions: string
  /** Tools the server listed at connect time. */
  readonly tools: readonly Tool[]
  /** Call one tool on behalf of a session. */
  call(name: string, args: unknown, agent: Agent | undefined,
       signal: AbortSignal | undefined): Promise<CallToolResult>
  /** Call one tool on behalf of a session id that no longer has an Agent. */
  callAs(caller: string, name: string, args: unknown): Promise<CallToolResult>
  /** Close the transport. */
  dispose(): Promise<void>
}

/**
 * Open the connection once.
 *
 * `notifications/message` params go straight to `onEvent`; a throwing handler
 * is logged instead of breaking the transport. A successful `connect_game`
 * reports the calling session to `onConnectGame`.
 * @param ctx - plugin context owning the child process.
 * @param config - resolved server config.
 * @param onEvent - receiver for each notification's params.
 * @param onConnectGame - receiver for the session that attached the game.
 * @returns the live connection handle.
 */
export async function open(
  ctx: Context,
  config: Config,
  onEvent: (params: unknown) => void,
  onConnectGame: (agent: unknown) => void = () => {},
  onClose: () => void = () => {},
): Promise<OpenedConnection> {
  const client = new Client({ name: 'dsh-ra2yr-agent', version: '0.1.0' }, { capabilities: {} })
  client.setNotificationHandler('notifications/message',
    { params: LoggingMessageNotificationParamsSchema },
    (params: unknown) => {
      try {
        onEvent(params)
      } catch (error: unknown) {
        ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): event handler failed: ${String(error)}`)
      }
    })

  const transport = createTransport(config)
  const tail = createStderrTail(config.serverName)
  if (transport instanceof StdioClientTransport) tail.attach(transport.stderr)
  await client.connect(transport)
  client.onclose = () => {
    tail.report(`MCP server "${config.serverName}" disconnected`)
    onClose()
  }
  client.onerror = (error: unknown) => {
    tail.report(`MCP server "${config.serverName}" failed: ${String(error)}`)
  }
  const serverText = client.getInstructions()?.trimEnd() ?? ''
  const instructions = serverText === ''
    ? ''
    : `### MCP server: ${config.serverName}\n\n${serverText}`
  const tools = (await client.listTools(undefined, { cacheMode: 'refresh' })).tools
  let closed = false

  const invoke = async (caller: string, agent: Agent | undefined, name: string,
                       args: unknown, signal: AbortSignal | undefined): Promise<CallToolResult> => {
    const tool = tools.find(candidate => candidate.name === name)
    const result = await client.callTool(
      { name, arguments: args as Record<string, unknown>, _meta: { [CLIENT_META]: caller } },
      {
        ...(signal === undefined ? {} : { signal }),
        ...(tool === undefined ? {} : { toolDefinition: tool }),
        timeout: config.toolCallTimeoutMs,
      },
    )
    // Whoever connects owns a legacy server's events; a failed call keeps the
    // previous owner. Seat-aware servers target events themselves.
    if (name === 'connect_game' && !result.isError) onConnectGame(agent)
    return result
  }

  return {
    instructions,
    tools,
    async call(name, args, agent, signal): Promise<CallToolResult> {
      // The server routes by caller, so the session identity travels out of
      // band in `_meta`; it must never be a model-settable argument.
      return invoke(agent === undefined ? '' : String(agent.session.id), agent, name, args, signal)
    },
    async callAs(caller, name, args): Promise<CallToolResult> {
      // Released sessions have no Agent left, so only their identity remains.
      return invoke(caller, undefined, name, args, undefined)
    },
    async dispose(): Promise<void> {
      if (closed) return
      closed = true
      await client.close()
    },
  }
}
