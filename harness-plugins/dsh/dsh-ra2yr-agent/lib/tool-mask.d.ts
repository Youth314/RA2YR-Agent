/**
 * Which tools the single game preset may keep from its inherited surface.
 *
 * The preset mounts its own tool rows, but an agent also inherits every tool
 * registered at the profile root (CodeGraph, web, skills, subagent control,
 * image generation...). Restrictions filter that inherited surface by exact
 * name, so this list names the preset's own tools and its MCP namespace.
 *
 * @module dsh-ra2yr-agent/tool-mask
 */
/** Model-facing prefix of this server's tools. */
export declare const TOOL_PREFIX = "mcp__ra2yr__";
/** Tools mounted inside the preset itself. */
export declare const PRESET_TOOL_NAMES: readonly string[];
/**
 * Keep the preset's own tools and this server's namespace, drop the rest.
 * @param names - tools visible to the preset's parent scope.
 * @returns the exact allow list, sorted for a stable signature.
 */
export declare function maskAllow(names: readonly string[]): string[];
/** What a restriction needs from the surrounding registries. */
export interface MaskEnvironment<A extends object> {
    /** Preset that receives a mask; every other Agent is left alone. */
    readonly presetId: string;
    /** Preset an Agent composes, or undefined before one is chosen. */
    composed(agent: A): string | undefined;
    /** Tools visible to the Agent's parent scope. */
    inheritedToolNames(agent: A): readonly string[];
    /** Install a restriction at the Agent scope; returns its disposer. */
    restrict(agent: A, allow: readonly string[]): () => void;
    /** Report a failed reconcile without aborting Agent creation. */
    warn(message: string, error: unknown): void;
}
/**
 * Keep the preset's Agents restricted to the preset's own tools.
 *
 * `restrict()` re-emits `tools/change`, so a listener that reconciles on that
 * event re-enters itself before the new mask is recorded. One reconcile runs at
 * a time; an event raised by the restriction itself is absorbed, and the outer
 * `reconcileAll` still visits every Agent.
 */
export declare class PresetToolMask<A extends object> {
    #private;
    constructor(environment: MaskEnvironment<A>);
    /** Bring one Agent's restriction in line with its current inherited tools. */
    reconcile(agent: A): void;
    /** Reconcile every live Agent; safe to call from a registry event. */
    reconcileAll(agents: readonly A[]): void;
    /** Drop one Agent's restriction; leaving the preset removes it immediately. */
    forget(agent: A): void;
    /** Release every installed restriction. */
    dispose(): void;
}
