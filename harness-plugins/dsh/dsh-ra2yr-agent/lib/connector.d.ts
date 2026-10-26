/**
 * MCP connection for one server, with server notifications surfaced.
 *
 * The stock bridge keeps its SDK client private and drops
 * `notifications/message`, so this module opens its own connection. It only
 * depends on the package's public tool-definition helper and the MCP SDK, so
 * the built output never imports another package's TypeScript sources.
 *
 * @module
 */
import type { Context } from '@deepseek-ai/cordis';
import type { Config } from './config.ts';
/** Live connection owned by one plugin instance. */
export interface Connection {
    /** Server-provided instructions, wrapped for the system prompt; empty when absent. */
    instructions(): string;
    /** Unregister every tool this connection registered and close the transport. */
    dispose(): Promise<void>;
}
/**
 * Connect once and publish the server's tools on `ctx.tools`.
 *
 * `notifications/message` params go straight to `onEvent`; a throwing handler
 * is logged instead of breaking the transport.
 * @param ctx - plugin context owning the tool registrations.
 * @param config - resolved server and policy config.
 * @param onEvent - receiver for each notification's params.
 * @returns the live connection handle.
 */
export declare function connect(ctx: Context, config: Config, onEvent: (params: unknown) => void, onConnectGame?: (agent: unknown) => void): Promise<Connection>;
