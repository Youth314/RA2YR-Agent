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
import type { Context } from '@deepseek-ai/cordis';
import type { Agent } from '@deepseek-ai/dsh-agent';
import type { CallToolResult, Tool } from '@modelcontextprotocol/client';
import type { Config } from './config.ts';
import { type HostLogger } from './host-log.ts';
/** Metadata key the server reads the calling session from. */
export declare const CLIENT_META = "ra2yr/client";
/** Metadata key naming the session workspace `game_python` may use. */
export declare const WORKSPACE_META = "ra2yr/workspace";
/**
 * Readable message for an aborted MCP call.
 *
 * The SDK rejects with `String(reason)`, so an object reason such as the
 * bridge's `{ kind: 'user' }` would otherwise surface as `[object Object]`.
 * @param signal - the aborted call's signal, when there is one.
 * @returns the message the model should see instead.
 */
export declare function cancelledMessage(signal: AbortSignal | undefined): string;
/** A connected server: its description, its tools and the call path. */
export interface OpenedConnection {
    /** Instructions the server published, already framed for the system prompt. */
    readonly instructions: string;
    /** Latest tool list; replaced in place when the server announces a change. */
    tools: Tool[];
    /** Observe tool-list refreshes; returns a stop function. */
    onToolsChanged(listener: (tools: readonly Tool[]) => void): () => void;
    /** Ask the server for its current list and notify listeners. */
    refreshTools(): Promise<void>;
    /** Call one tool on behalf of a session. */
    call(name: string, args: unknown, agent: Agent | undefined, signal: AbortSignal | undefined): Promise<CallToolResult>;
    /** Call one tool on behalf of a session id that no longer has an Agent. */
    callAs(caller: string, name: string, args: unknown): Promise<CallToolResult>;
    /** Explicit in-memory diagnostics; untrusted stderr is never automatically persisted. */
    diagnose?(): {
        stderrTail: string;
    };
    /** Close the transport. */
    dispose(): Promise<void>;
}
export declare function open(ctx: Context, config: Config, onEvent: (params: unknown) => void, onSeatBound?: (agent: unknown) => void, onClose?: () => void, logger?: HostLogger): Promise<OpenedConnection>;
