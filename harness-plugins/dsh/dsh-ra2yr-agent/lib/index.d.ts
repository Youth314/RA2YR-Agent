/**
 * Keep one preset's prompt free of the profile's unrelated guidance, and serve
 * the settings page's configuration, preparation and match routes.
 *
 * The preset mounts its own tools and persona; prompt sections are still
 * assembled from every registered row, so sections owned by plugins the preset
 * does not carry (CodeGraph, other MCP servers, deliverable guidance) are
 * withdrawn here by exact name with empty text. Retirement notices and
 * complete sections are preserved; a complete section outside the kept list
 * cannot be removed and is reported once.
 *
 * @module dsh-ra2yr-agent
 */
import type { Context } from '@deepseek-ai/cordis';
import z from '@deepseek-ai/schemastery';
/** Cordis plugin name used by loader diagnostics. */
export declare const name = "ra2yr-agent";
/** Profile tool registry is the activation prerequisite; sections match by name. */
export declare const inject: string[];
/** Resolved plugin config. */
export interface Config {
    /** Preset whose Agents keep only this server's sections. */
    presetId: string;
    /** Exact system-prompt section names that preset's Agents may carry; other active sections are withdrawn. */
    keepSections: string[];
    /** Checkout root for preparation and legacy config compatibility; empty resolves from this module. */
    repoRoot: string;
    /** Injected message source kinds that a RA2YR turn drops instead of reading. */
    dropSources: string[];
}
/** Schema with the defaults the loader applies before `apply` runs. */
export declare const Config: z<Partial<Config>, Config>;
/**
 * Keep one preset's prompt free of the profile's unrelated guidance.
 * @param ctx - profile-root plugin context owning the listeners and routes.
 * @param config - preset identity and the section names that survive.
 */
export declare function apply(ctx: Context, config: Config): void;
export type { PrepareSections } from './prepare-scope.ts';
