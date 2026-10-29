/**
 * Profile-root half of the bundle: one MCP child process for the whole profile.
 *
 * Mounted in the host plane, so exactly one connection exists no matter how
 * many presets publish its tools. Preset rows inject the published service and
 * register only the tools their preset is allowed to see.
 *
 * @module dsh-ra2yr-agent/connection
 */
import type { Context } from '@deepseek-ai/cordis';
import { Service } from '@deepseek-ai/cordis';
import type { Agent } from '@deepseek-ai/dsh-agent';
import type { CallToolResult } from '@modelcontextprotocol/client';
import type { Tool } from '@modelcontextprotocol/client';
import { Config as ConfigSchema, type Config } from './config.ts';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-connection";
/** The bridge delivers through these services, so wait for them. */
export declare const inject: string[];
declare module '@deepseek-ai/cordis' {
    interface Context {
        /** The profile's single RA2YR MCP connection. */
        ra2yrConnection: Ra2yrConnection;
    }
}
/**
 * The connection every preset shares.
 *
 * Construction starts the child process; callers wait with {@link whenReady}
 * before publishing anything derived from the server's tool list.
 */
export declare class Ra2yrConnection extends Service {
    #private;
    static inject: string[];
    private readonly started;
    private opened;
    private connecting;
    private failure;
    constructor(ctx: Context, config: Config);
    /**
     * Give up the host role on behalf of a session that was just disposed.
     *
     * Without this a closed host session keeps the role for the life of the MCP
     * process, and every later host session is refused.
     */
    releaseHost(sessionId: string): void;
    /** Resolve once the child process answered `initialize`. */
    whenReady(): Promise<void>;
    /** Server instructions, empty until the connection is ready. */
    instructions(): string;
    /** Tools the server listed at connect time. */
    tools(): readonly Tool[];
    /** Start-up failure, if any, so the tools row can report it instead of hanging. */
    get startupFailure(): unknown;
    /** Call one tool on behalf of a session. */
    call(tool: string, args: unknown, agent: Agent | undefined, signal: AbortSignal | undefined): Promise<CallToolResult>;
}
/**
 * Publish the connection for the profile.
 * @param ctx - profile-root context.
 * @param config - transport, server name and delivery policy.
 */
export declare function apply(ctx: Context, config: Config): Promise<void>;
export { ConfigSchema as Config };
