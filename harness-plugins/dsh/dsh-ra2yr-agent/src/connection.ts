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

  private readonly started: Promise<OpenedConnection>
  private opened: OpenedConnection | undefined
  private failure: unknown

  constructor(ctx: Context, config: Config) {
    super(ctx, 'ra2yrConnection')
    const bridge = createBridge(ctx, {
      serverName: config.serverName,
      maxPending: config.maxPending,
      targetSession: config.targetSession,
    })
    this.started = open(ctx, config, bridge.notify, bridge.setOwner).then(
      (connection) => {
        this.opened = connection
        return connection
      },
      (error: unknown) => {
        this.failure = error
        throw error
      },
    )
    // A rejection nobody awaited must not crash the profile.
    this.started.catch(() => {})
    ctx.effect(() => () => {
      const connection = this.opened
      this.opened = undefined
      if (connection !== undefined) void connection.dispose()
    }, 'ra2yr-connection.dispose')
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
    void connection.callAs(sessionId, 'release_host', {}).catch(() => {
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
    const connection = await this.started
    return connection.call(tool, args, agent, signal)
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
