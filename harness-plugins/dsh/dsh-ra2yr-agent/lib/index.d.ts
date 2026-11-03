/**
 * Narrow what a battle Agent can see: its inherited tools and its system prompt.
 *
 * The preset that composes this server decides which tools EXIST and which
 * persona text the Agent carries; this row decides what reaches that Agent's
 * requests. Two registries are narrowed separately because they are separate:
 * `ctx.tools.restrict()` filters the tool layer, while prompt sections are
 * contributed by their own rows and are filtered in the assembly waterfall.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only tool trigger: a rebind announces `agent-preset/selected`,
 * and `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent
 */
import type { Context } from '@deepseek-ai/cordis';
import z from '@deepseek-ai/schemastery';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-agent";
/** Services the narrowing is built from; the preset registry is read lazily. */
export declare const inject: string[];
/** Resolved plugin config. */
export interface Config {
    /** Preset whose Agents keep only this server's tools and sections. */
    presetId: string;
    /** Preset that only runs the match lifecycle. */
    hostPresetId: string;
    /** Model-facing name prefix that identifies this server's tools. */
    toolPrefix: string;
    /** Exact system-prompt section names a player Agent may carry. */
    keepSections: string[];
    /** Exact system-prompt section names a host Agent may carry. */
    hostKeepSections: string[];
    /** Checkout root for preparation and legacy config compatibility; empty resolves from this module. */
    repoRoot: string;
    /** Injected message source kinds that a RA2YR turn drops instead of reading. */
    dropSources: string[];
    /** Tools the host preset may not call; picking a wrong spawner is the real risk. */
    denyInHost: string[];
}
/** Schema with the defaults the loader applies before `apply` runs. */
export declare const Config: z<Partial<Config>, Config>;
/**
 * Keep a preset's Agents on this server's tools and sections, and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity, surviving tool prefix and section names.
 */
export declare function apply(ctx: Context, config: Config): void;
export type { PrepareSections } from './prepare-scope.ts';
