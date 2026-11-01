/**
 * Delivery policy for server events: buffer them, merge repeats, and hand the
 * batch to the game agent at the moment it can accept model-facing context.
 *
 * Targeted events belong to the current seat holder and carry a match id and
 * seat epoch, so transfers and directory reuse cannot inherit stale queues.
 * Untargeted legacy events fall back to the configured session or `connect_game`
 * owner; they wait in a queue when no suitable live Agent exists.
 *
 * @module
 */
import type { Context } from '@deepseek-ai/cordis';
import type { ContextFormed } from '@deepseek-ai/dsh-llm';
import type { NoticeEnvelope } from './notice.js';
export type { NoticeEnvelope } from './notice.js';
declare module '@deepseek-ai/dsh-llm' {
    interface MessageSourceMap {
        /** Model input formed from one or more MCP server events. */
        'ra2yr-mcp-event': {
            readonly kind: 'ra2yr-mcp-event';
            /** Event names represented by this message. */
            readonly events: readonly string[];
            /** Number of raw events merged into this message. */
            readonly count: number;
            /** Whether the batch interrupted an active turn. */
            readonly urgent: boolean;
        } & ContextFormed;
    }
}
/** Queued notices merged under one name. */
export interface QueueEntry {
    readonly notice: string;
    /** How many notices were merged under this name. */
    count: number;
    /** Bounded payload samples, oldest first. */
    readonly samples: NoticeEnvelope[];
}
/** Delivery settings fixed at plugin load. */
export interface BridgeConfig {
    /** MCP server name; events arriving for another server are ignored. */
    readonly serverName: string;
    /** Cap on queued events. */
    readonly maxPending: number;
    /** Fallback session for untargeted events; seat-targeted notices use envelope.target. */
    readonly targetSession: string;
}
/**
 * Install the delivery policy.
 * @param ctx - plugin context carrying agents, sessions and the tool registry.
 * @param config - server namespace and queue limits.
 * @returns a handler that accepts one notification payload.
 */
/** Delivery face of the bridge: the notification sink plus the owner binding. */
export interface Bridge {
    /** Accept one `notifications/message` payload. */
    notify(params: unknown): void;
    /** Bind the session that just connected the game; drops any backlog. */
    setOwner(agent: unknown): void;
}
export declare function createBridge(ctx: Context, config: BridgeConfig): Bridge;
