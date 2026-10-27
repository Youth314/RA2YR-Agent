/**
 * Narrow a battle Agent's inherited tool set to this server's own tools.
 *
 * The preset that composes this server decides which tools EXIST; this row
 * decides which inherited tools one of its Agents keeps. `ctx.tools.restrict()`
 * is the registry's own per-scope filter: masked tools leave the prompt, the
 * lookup and the dispatch table, so they become indistinguishable from tools
 * that were never registered.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only trigger: a rebind announces `agent-preset/selected`, and
 * `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent/surface
 */
import type { Context } from '@deepseek-ai/cordis';
import z from '@deepseek-ai/schemastery';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-surface";
/** Services the mask is built from; the preset registry is read lazily. */
export declare const inject: string[];
/** Resolved plugin config. */
export interface Config {
    /** Preset whose Agents keep only this server's tools. */
    presetId: string;
    /** Model-facing name prefix that identifies this server's tools. */
    toolPrefix: string;
}
/** Schema with the defaults the loader applies before `apply` runs. */
export declare const Config: z<Partial<Config>, Config>;
/**
 * Keep a preset's Agents on this server's tools and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity and the tool-name prefix that survives.
 */
export declare function apply(ctx: Context, config: Config): void;
