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

  private readonly started: Promise<void>
  private opened: OpenedConnection | undefined
  private connecting: Promise<OpenedConnection> | undefined
  private failure: unknown

  constructor(ctx: Context, config: Config) {
    super(ctx, 'ra2yrConnection')
    const bridge = createBridge(ctx, {
      serverName: config.serverName,
      maxPending: config.maxPending,
      targetSession: config.targetSession,
    })
    this.#config = config
    this.#ctx = ctx
    this.#bridge = bridge
    this.started = this.#waitReady()
    this.started.catch(() => {})
    ctx.effect(() => () => {
      const connection = this.opened
      this.opened = undefined
      if (connection !== undefined) void connection.dispose()
    }, 'ra2yr-connection.dispose')
  }

  readonly #ctx: Context
  readonly #config: Config
  readonly #bridge: ReturnType<typeof createBridge>

  /**
   * Open one child process, or reuse the live one.
   *
   * A stdio server that dies takes its tools with it until the profile is
   * reloaded; reopening on the next call keeps a crash from ending the session.
   */
  #connect(): Promise<OpenedConnection> {
    if (this.opened !== undefined) return Promise.resolve(this.opened)
    if (this.connecting !== undefined) return this.connecting
    this.connecting = open(this.#ctx, this.#config, this.#bridge.notify, this.#bridge.setOwner,
      () => { this.opened = undefined })
      .then((connection) => {
        this.opened = connection
        this.connecting = undefined
        return connection
      }, (error: unknown) => {
        this.connecting = undefined
        this.failure = error
        throw error
      })
    return this.connecting
  }

  /**
   * Connect, retrying until the child answers.
   *
   * A failed launch used to leave the profile without tools for the rest of
   * its life: nothing published them, so nothing ever asked the connection
   * again. Retrying turns a slow or transient start into a delay instead of a
   * dead end, and the delay is what the operator sees in the log.
   */
  async #waitReady(): Promise<void> {
    let attempt = 0
    for (;;) {
      try {
        await this.#connect()
        return
      } catch (error: unknown) {
        attempt += 1
        this.#ctx.logger.error(
          `dsh-ra2yr-agent: cannot start the ${this.#config.serverName} MCP server `
          + `(attempt ${String(attempt)}): ${String(error)}`)
        const delay = Math.min(1000 * 2 ** Math.min(attempt - 1, 4), 15_000)
        await new Promise(resolve => setTimeout(resolve, delay))
      }
    }
  }

  /** Run one call, reopening once when the transport under it has died. */
  async #use<T>(action: (connection: OpenedConnection) => Promise<T>): Promise<T> {
    const connection = await this.#connect()
    try {
      return await action(connection)
    } catch (error: unknown) {
      this.opened = undefined
      this.connecting = undefined
      void connection.dispose().catch(() => {})
      const retried = await this.#connect()
      return action(retried)
    }
  }

  /**
   * Give up the host role on behalf of a session that was just disposed.
   *
   * Without this a closed host session keeps the role for the life of the MCP
   * process, and every later host session is refused.
   */
  releaseHost(sessionId: string): void {
    const connection = this.opened
    if (connection === undefined || sessionId === '') return
    void this.#use(current => current.callAs(sessionId, 'release_host', {})).catch(() => {
      // A server without the tool, or a session that was not the host.
    })
  }

  /** Resolve once the child process answered `initialize`. */
  async whenReady(): Promise<void> {
    await this.started
  }

  /** Server instructions, empty until the connection is ready. */
  instructions(): string {
    return this.opened?.instructions ?? ''
  }

  /** Tools the server listed at connect time. */
  tools(): readonly Tool[] {
    return this.opened?.tools ?? []
  }

  /** Start-up failure, if any, so the tools row can report it instead of hanging. */
  get startupFailure(): unknown {
    return this.failure
  }

  /** Call one tool on behalf of a session. */
  async call(tool: string, args: unknown, agent: Agent | undefined,
             signal: AbortSignal | undefined): Promise<CallToolResult> {
    return this.#use(connection => connection.call(tool, args, agent, signal))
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
