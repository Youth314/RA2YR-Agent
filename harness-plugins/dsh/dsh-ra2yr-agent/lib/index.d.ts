/**
 * RA2YR agent bundle: connects the game's MCP server and delivers its events to
 * the game agent.
 *
 * This plugin replaces `@deepseek-ai/dsh-mcp-client` for the RA2YR server only,
 * because the stock bridge keeps its SDK client private and drops
 * `notifications/message`. Tool registration still goes through the stock
 * helpers, so the model-facing tool surface is unchanged.
 *
 * @module dsh-ra2yr-agent
 */
import type { Context } from '@deepseek-ai/cordis';
import { Config as ConfigSchema, type Config } from './config.ts';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-agent";
/** Services required by this plugin. */
export declare const inject: string[];
export { ConfigSchema as Config };
export { readEnvelope } from './bridge.ts';
export type { NoticeEnvelope, QueueEntry } from './bridge.ts';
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
