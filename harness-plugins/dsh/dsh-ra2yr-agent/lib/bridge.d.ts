/**
 * Delivery policy for server events: buffer them, merge repeats, and hand the
 * batch to the game agent at the moment it can accept model-facing context.
 *
 * Only non-interrupt events are ever queued; everything else is delivered on
 * arrival. A queue that reaches the cap is delivered immediately, because a
 * long tool call may leave no step boundary to flush at.
 *
 * @module
 */
import type { Context } from '@deepseek-ai/cordis';
import type { ContextFormed } from '@deepseek-ai/dsh-llm';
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
/** One notice as the server wrote it into the notification payload. */
export interface NoticeEnvelope {
    readonly notice: string;
    readonly frame?: number;
    readonly data?: unknown;
    readonly urgent?: boolean;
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
    /** Session identity that always wins; empty discovers from mounted tools. */
    readonly targetSession: string;
}
/** Narrow an untrusted notification payload to an envelope. */
export declare function readEnvelope(params: unknown): NoticeEnvelope | undefined;
/**
 * Install the delivery policy.
 * @param ctx - plugin context carrying agents, sessions and the tool registry.
 * @param config - server namespace and queue limits.
 * @returns a handler that accepts one notification payload.
 */
export declare function createBridge(ctx: Context, config: BridgeConfig): (params: unknown) => void;
