/**
 * Profile-root half of the bundle: one MCP child process for the whole profile.
 *
 * Mounted in the host plane, so exactly one connection exists no matter how
 * many presets publish its tools. Preset rows inject the published service and
 * register only the tools their preset is allowed to see.
 *
 * @module dsh-ra2yr-agent/connection
 */

import type { Context } from '@deepseek-ai/cordis'
import { Service } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type { CallToolResult } from '@modelcontextprotocol/client'
import type { Tool } from '@modelcontextprotocol/client'
import { Config as ConfigSchema, type Config } from './config.ts'
import { open } from './connector.ts'
import type { OpenedConnection } from './connector.ts'
import { createBridge } from './bridge.ts'

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-connection'

/** The bridge delivers through these services, so wait for them. */
export const inject = ['agents', 'sessions']

declare module '@deepseek-ai/cordis' {
  interface Context {
    /** The profile's single RA2YR MCP connection. */
    ra2yrConnection: Ra2yrConnection
  }
}

/**
 * The connection every preset shares.
 *
 * Construction starts the child process; callers wait with {@link whenReady}
 * before publishing anything derived from the server's tool list.
 */
export class Ra2yrConnection extends Service {
  static inject = ['agents', 'sessions']

  // Plain properties, never `#private`: Cordis serves a Service through views
  // created from its prototype, and a private brand check fails on a view —
  // every call would throw "Receiver must be an instance of class ...".
  // Mutable life lives in one shared object so a view and the instance agree.
  private readonly state: {
    started: Promise<void>
    opened: OpenedConnection | undefined
    connecting: Promise<OpenedConnection> | undefined
    failure: unknown
  } = { started: Promise.resolve(), opened: undefined, connecting: undefined, failure: undefined }
  private readonly hostContext: Context
  private readonly settings: Config
  private readonly bridge: ReturnType<typeof createBridge>

  constructor(ctx: Context, config: Config) {
    super(ctx, 'ra2yrConnection')
    const bridge = createBridge(ctx, {
      serverName: config.serverName,
      maxPending: config.maxPending,
      targetSession: config.targetSession,
    })
    this.settings = config
    this.hostContext = ctx
    this.bridge = bridge
    this.state.started = this.waitReady()
    this.state.started.catch(() => {})
    ctx.effect(() => () => {
      const connection = this.state.opened
      this.state.opened = undefined
      if (connection !== undefined) void connection.dispose()
    }, 'ra2yr-connection.dispose')
  }

  /**
   * Open one child process, or reuse the live one.
   *
   * A stdio server that dies takes its tools with it until the profile is
   * reloaded; reopening on the next call keeps a crash from ending the session.
   */
  private connect(): Promise<OpenedConnection> {
    const state = this.state
    if (state.opened !== undefined) return Promise.resolve(state.opened)
    if (state.connecting !== undefined) return state.connecting
    state.connecting = open(this.hostContext, this.settings, this.bridge.notify,
      this.bridge.setOwner, () => { state.opened = undefined })
      .then((connection) => {
        state.opened = connection
        state.connecting = undefined
        return connection
      }, (error: unknown) => {
        state.connecting = undefined
        state.failure = error
        throw error
      })
    return state.connecting
  }

  /**
   * Connect, retrying until the child answers.
   *
   * A failed launch used to leave the profile without tools for the rest of
   * its life: nothing published them, so nothing ever asked the connection
   * again. Retrying turns a slow or transient start into a delay instead of a
   * dead end, and the delay is what the operator sees in the log.
   */
  private async waitReady(): Promise<void> {
    let attempt = 0
    const timeoutMs = this.settings.startupTimeoutMs ?? 15_000
    const deadline = Date.now() + timeoutMs
    for (;;) {
      try {
        await this.connect()
        return
      } catch (error) {
        attempt += 1
        const remaining = deadline - Date.now()
        this.hostContext.logger.error(
          `dsh-ra2yr-agent: cannot start the ${this.settings.serverName} MCP server `
          + `(attempt ${String(attempt)}; inspect explicit diagnostics)`)
        if (remaining <= 0) {
          throw new Error(
            `dsh-ra2yr-agent: ${this.settings.serverName} MCP server did not start within `
            + `${String(timeoutMs)}ms: ${error instanceof Error ? error.message : String(error)}`,
          )
        }
        const delay = Math.min(1000 * 2 ** Math.min(attempt - 1, 4), 15_000, remaining)
        await new Promise(resolve => setTimeout(resolve, delay))
      }
    }
  }

  /** Never replay a submitted call: a transport error can hide completed side effects. */
  private async use<T>(action: (connection: OpenedConnection) => Promise<T>): Promise<T> {
    const connection = await this.connect()
    return action(connection)
  }

  /** Resolve once the child process answered `initialize`. */
  async whenReady(): Promise<void> {
    await this.state.started
  }

  /** Server instructions, empty until the connection is ready. */
  instructions(): string {
    return this.state.opened?.instructions ?? ''
  }

  /** Latest tool list; refreshed when the server announces a change. */
  tools(): readonly Tool[] {
    return this.state.opened?.tools ?? []
  }

  /** Observe tool-list refreshes from the live server. */
  onToolsChanged(listener: (tools: readonly Tool[]) => void): () => void {
    const connection = this.state.opened
    if (connection === undefined) throw new Error('RA2YR connection is not ready')
    return connection.onToolsChanged(listener)
  }

  /** Ask the server for its current tool list and notify listeners. */
  async refreshTools(): Promise<void> {
    const connection = this.state.opened
    if (connection === undefined) throw new Error('RA2YR connection is not ready')
    await connection.refreshTools()
  }

  /** Start-up failure, if any, so the tools row can report it instead of hanging. */
  get startupFailure(): unknown {
    return this.state.failure
  }

  /** Call one tool on behalf of a session. */
  async call(tool: string, args: unknown, agent: Agent | undefined,
             signal: AbortSignal | undefined): Promise<CallToolResult> {
    return this.use(connection => connection.call(tool, args, agent, signal))
  }

  /** Call one tool as a fixed caller identity, for profile-global host surfaces. */
  async callAs(caller: string, tool: string, args: unknown): Promise<CallToolResult> {
    return this.use(connection => connection.callAs(caller, tool, args))
  }
}

/**
 * Publish the connection for the profile.
 * @param ctx - profile-root context.
 * @param config - transport, server name and delivery policy.
 */
export async function apply(ctx: Context, config: Config): Promise<void> {
  const connection = new Ra2yrConnection(ctx, config)
  // Mounting must not block the profile on a game server that is slow to
  // answer; the publisher rows wait for readiness instead.
  if (config.failOnStartupError) await connection.whenReady()
}

export { ConfigSchema as Config }
