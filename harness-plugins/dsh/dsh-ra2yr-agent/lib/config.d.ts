/**
 * Config for the RA2YR MCP bridge: one MCP server connection plus the delivery
 * policy that decides when its events reach the game agent.
 *
 * @module
 */
import z from '@deepseek-ai/schemastery';
/** Resolved plugin config. */
export interface Config {
    /** Transport used to reach the MCP server. */
    transport: 'stdio' | 'streamable-http';
    /** Namespace for `mcp__<serverName>__<tool>` names; also the event filter. */
    serverName: string;
    /** Executable started for the stdio transport. */
    command: string;
    /** Arguments passed to `command` without shell interpolation. */
    args: string[];
    /** Extra environment merged over the scrubbed parent environment. */
    env: Record<string, string>;
    /** Working directory for the child process. */
    cwd: string;
    /** MCP endpoint used by the Streamable HTTP transport. */
    url: string;
    /** Extra request headers for the Streamable HTTP transport. */
    headers: Record<string, string>;
    /** Timeout for one tool call in milliseconds. */
    toolCallTimeoutMs: number;
    /** Reject plugin activation when the initial connection fails. */
    failOnStartupError: boolean;
    /** Queued events tolerated before the bridge delivers immediately. */
    maxPending: number;
    /**
     * Session identity to deliver to. Leave empty: the session that calls
     * `connect_game` owns the events and is resolved at connect time.
     */
    targetSession: string;
    /**
     * Upstream tool names a preset may publish. Empty publishes every tool; the
     * connection row ignores this field.
     */
    tools: string[];
    /** Include MCP tools explicitly marked as learning extensions. */
    includeExtensions: boolean;
}
/** Schema with the defaults the loader applies before `apply` runs. */
export declare const Config: z<Partial<Config>, Config>;
