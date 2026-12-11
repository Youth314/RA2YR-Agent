/**
 * Which tools the single game preset may keep from its inherited surface.
 *
 * The preset mounts its own tool rows, but an agent also inherits every tool
 * registered at the profile root (CodeGraph, skills, subagent control, image
 * generation...). Restrictions filter that inherited surface by exact name, so
 * this list names the preset's own tools and its MCP namespace.
 *
 * @module dsh-ra2yr-agent/tool-mask
 */
/** Model-facing prefix of this server's tools. */
export const TOOL_PREFIX = 'mcp__ra2yr__';
/** Tools mounted inside the preset itself. */
export const PRESET_TOOL_NAMES = [
    'read',
    'read_image',
    'write',
    'edit',
    'glob',
    'grep',
    'bash',
    'job_output',
    'job_list',
    'job_kill',
    'web_search',
    'web_fetch',
];
/**
 * Keep the preset's own tools and this server's namespace, drop the rest.
 * @param names - tools visible to the preset's parent scope.
 * @returns the exact allow list, sorted for a stable signature.
 */
export function maskAllow(names) {
    const mounted = new Set(PRESET_TOOL_NAMES);
    const allow = new Set();
    for (const name of names) {
        if (mounted.has(name) || name.startsWith(TOOL_PREFIX))
            allow.add(name);
    }
    return [...allow].sort();
}
/**
 * Keep the preset's Agents restricted to the preset's own tools.
 *
 * `restrict()` re-emits `tools/change`, so a listener that reconciles on that
 * event re-enters itself before the new mask is recorded. One reconcile runs at
 * a time; an event raised by the restriction itself is absorbed, and the outer
 * `reconcileAll` still visits every Agent.
 */
export class PresetToolMask {
    #environment;
    #masks = new Map();
    #reconciling = false;
    constructor(environment) {
        this.#environment = environment;
    }
    /** Bring one Agent's restriction in line with its current inherited tools. */
    reconcile(agent) {
        if (this.#reconciling)
            return;
        this.#reconciling = true;
        try {
            this.#apply(agent);
        }
        catch (error) {
            this.#environment.warn('ra2yr: inherited-tool mask failed', error);
        }
        finally {
            this.#reconciling = false;
        }
    }
    /** Reconcile every live Agent; safe to call from a registry event. */
    reconcileAll(agents) {
        for (const agent of agents)
            this.reconcile(agent);
    }
    /** Drop one Agent's restriction; leaving the preset removes it immediately. */
    forget(agent) {
        const current = this.#masks.get(agent);
        this.#masks.delete(agent);
        current?.dispose();
    }
    /** Release every installed restriction. */
    dispose() {
        for (const current of this.#masks.values())
            current.dispose();
        this.#masks.clear();
    }
    #apply(agent) {
        const environment = this.#environment;
        if (environment.composed(agent) !== environment.presetId) {
            this.forget(agent);
            return;
        }
        const allow = maskAllow(environment.inheritedToolNames(agent));
        // The preset scope may not have contributed its tools yet; a later
        // tools/change re-runs this instead of installing an empty mask.
        if (allow.length === 0)
            return;
        const signature = allow.join(',');
        const current = this.#masks.get(agent);
        if (current?.signature === signature)
            return;
        const dispose = environment.restrict(agent, allow);
        this.#masks.set(agent, { signature, dispose });
        current?.dispose();
    }
}
