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
    static inject: string[];
    private readonly state;
    private readonly hostContext;
    private readonly settings;
    private readonly bridge;
    constructor(ctx: Context, config: Config);
    /**
     * Open one child process, or reuse the live one.
     *
     * A stdio server that dies takes its tools with it until the profile is
     * reloaded; reopening on the next call keeps a crash from ending the session.
     */
    private connect;
    /**
     * Connect, retrying until the child answers.
     *
     * A failed launch used to leave the profile without tools for the rest of
     * its life: nothing published them, so nothing ever asked the connection
     * again. Retrying turns a slow or transient start into a delay instead of a
     * dead end, and the delay is what the operator sees in the log.
     */
    private waitReady;
    /** Never replay a submitted call: a transport error can hide completed side effects. */
    private use;
    /** Resolve once the child process answered `initialize`. */
    whenReady(): Promise<void>;
    /** Server instructions, empty until the connection is ready. */
    instructions(): string;
    /** Latest tool list; refreshed when the server announces a change. */
    tools(): readonly Tool[];
    /** Observe tool-list refreshes from the live server. */
    onToolsChanged(listener: (tools: readonly Tool[]) => void): () => void;
    /** Ask the server for its current tool list and notify listeners. */
    refreshTools(): Promise<void>;
    /** Start-up failure, if any, so the tools row can report it instead of hanging. */
    get startupFailure(): unknown;
    /** Call one tool on behalf of a session. */
    call(tool: string, args: unknown, agent: Agent | undefined, signal: AbortSignal | undefined): Promise<CallToolResult>;
    /** Call one tool as a fixed caller identity, for profile-global host surfaces. */
    callAs(caller: string, tool: string, args: unknown): Promise<CallToolResult>;
}
/**
 * Publish the connection for the profile.
 * @param ctx - profile-root context.
 * @param config - transport, server name and delivery policy.
 */
export declare function apply(ctx: Context, config: Config): Promise<void>;
export { ConfigSchema as Config };
