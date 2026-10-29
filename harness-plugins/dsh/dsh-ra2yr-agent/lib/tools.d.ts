/**
 * Preset half of the bundle: publish the tools one preset may see.
 *
 * Every preset mounts this row and shares the profile's single connection. The
 * row decides the tool face: `tools` empty publishes everything, a list
 * publishes only those names, which is how a host preset offers lifecycle
 * operations without offering unit orders.
 *
 * @module dsh-ra2yr-agent/tools
 */
import type { Context } from '@deepseek-ai/cordis';
import { Config as ConfigSchema, type Config } from './config.ts';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-tools";
/** The connection comes from the profile-root row. */
export declare const inject: string[];
/** Model-facing name for one upstream tool. */
export declare function publicName(serverName: string, rawName: string): string;
/**
 * Register this preset's share of the server's tools.
 * @param ctx - preset-scope context carrying tools and the prompt.
 * @param config - server namespace and optional tool allow list.
 */
export declare function apply(ctx: Context, config: Config): Promise<void>;
export { ConfigSchema as Config };
