/**
 * MCP half of the bundle: connects the game's MCP server and delivers its
 * events to the game agent.
 *
 * This replaces `@deepseek-ai/dsh-mcp-client` for the RA2YR server only,
 * because the stock bridge keeps its SDK client private and drops
 * `notifications/message`. Tool registration still goes through the stock
 * helpers, so the model-facing tool surface is unchanged.
 *
 * Mounted INSIDE the `ra2yr` preset, which is what keeps the game tools off
 * every other Session.
 *
 * @module dsh-ra2yr-agent/mcp
 */
import type { Context } from '@deepseek-ai/cordis';
import { Config as ConfigSchema, type Config } from './config.ts';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-mcp";
/** Services required by this plugin. */
export declare const inject: string[];
export { ConfigSchema as Config };
export { readEnvelope } from './notice.ts';
export type { NoticeEnvelope } from './notice.ts';
export type { QueueEntry } from './bridge.ts';
/**
 * Connect the MCP server, publish its tools, its instructions and its events.
 *
 * Activation is blocked on the first connection and tool sync so consumers see
 * the tools immediately. Disposal closes the transport, unregisters the tools
 * and drops the prompt section this instance owns.
 * @param ctx - plugin context carrying tools, agents, sessions and the prompt.
 * @param config - resolved server and delivery config.
 */
export declare function apply(ctx: Context, config: Config): Promise<void>;
