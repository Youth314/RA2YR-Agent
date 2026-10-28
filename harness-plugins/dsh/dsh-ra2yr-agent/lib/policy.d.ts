/**
 * Reconcile the tool mask of one preset's Agents.
 *
 * Kept free of harness imports so the reconcile rules can be tested without a
 * running agent: the caller supplies the preset lookup, the visible tool names
 * and the live Agent list.
 *
 * The mask is an allow list of this server's own tools, applied through each
 * Agent's scope. `restrict()` only filters what a scope INHERITS, so the
 * preset's tools survive while every other inherited tool disappears from the
 * prompt, the lookup and the dispatch table. An allow list also excludes tools
 * that appear later, which a deny list would silently admit.
 *
 * @module dsh-ra2yr-agent/policy
 */
/** The registry slice that owns an Agent's tool view. */
export interface MaskScope {
    restrict(filter: {
        allow?: readonly string[];
        deny?: readonly string[];
    }): () => void;
}
/** The Agent slice this policy needs. */
export interface MaskAgent {
    readonly ctx: {
        readonly tools: MaskScope;
    };
}
/** Host facts the policy reads. */
export interface PolicyEnvironment<A extends MaskAgent> {
    /** Preset the Agent is composed from, or undefined while it is unbound. */
    composedPreset(agent: A): string | undefined;
    /** Every tool name that Agent can currently see. */
    visibleToolNames(agent: A): readonly string[];
    /** All live Agents, used when the registry changes. */
    liveAgents(): readonly A[];
}
/** Policy configuration resolved from the plugin row. */
export interface PolicyConfig {
    /** Presets whose Agents keep only this server's tools. */
    readonly presetIds: readonly string[];
    /** Model-facing name prefix that identifies this server's tools. */
    readonly toolPrefix: string;
    /** Preset allowed to keep extra, non-game tools such as `subagent`. */
    readonly hostPresetId?: string;
    /** Tool names the host preset keeps beyond this server's own. */
    readonly hostTools?: readonly string[];
}
export declare class SurfacePolicy<A extends MaskAgent> {
    #private;
    constructor(environment: PolicyEnvironment<A>, config: PolicyConfig);
    /** Bring one Agent's mask in line with its preset and visible tools. */
    reconcile(agent: A): void;
    /** Bring every live Agent's mask in line; called when the registry changes. */
    reconcileAll(): void;
    /**
     * Lift one Agent's mask without forgetting the preset.
     *
     * Used when a finished battle session is granted the profile's editing tools:
     * the mask is the only thing hiding them, so disposing it re-exposes every
     * inherited tool and the harness reports the additions for the next request.
     */
    release(agent: A): void;
    /** Put the mask back after a release. */
    restore(agent: A): void;
    /** Whether this Agent currently runs without the mask. */
    isReleased(agent: A): boolean;
    /** Drop one Agent's mask when it is disposed. */
    forget(agent: A): void;
    /** Drop every mask this policy owns. */
    dispose(): void;
}
