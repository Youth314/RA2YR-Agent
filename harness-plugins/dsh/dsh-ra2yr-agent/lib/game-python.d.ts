/**
 * Model-facing `game_python` adapter over the MCP run control tools.
 *
 * The MCP server exposes a script as a run handle (`game_python_start` /
 * `game_python_read` / `game_python_cancel` / `game_python_current`); the DSH
 * job registry owns the background job id, output ring, waiting, killing,
 * completion notices and the `job_*` tools. This row connects the two: it
 * starts a run, registers a `game_python` job whose producer polls chunks into
 * that job, and gives the model the same `mcp__<server>__game_python` name the
 * direct MCP tool used to carry.
 *
 * @module dsh-ra2yr-agent/game-python
 */
import type { Context } from '@deepseek-ai/cordis';
import z from '@deepseek-ai/schemastery';
declare module '@deepseek-ai/dsh-jobs' {
    interface JobKindMap {
        game_python: 'game_python';
    }
}
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-game-python";
/** The preset publishes this row only after the shared connection and tools exist. */
export declare const inject: string[];
/** Resolved adapter config. */
export interface Config {
    /** MCP tool namespace used in the public tool name (default `ra2yr`). */
    serverName?: string;
}
/** Schema with the defaults the loader applies before `apply` runs. */
export declare const Config: z<Partial<Config>, Config>;
/**
 * Publish the game_python adapter when a job registry is composed.
 * @param ctx - preset-scope context carrying tools and the shared connection.
 * @param config - MCP namespace used for the public tool name.
 */
export declare function apply(ctx: Context, config?: Config): void;
