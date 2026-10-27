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
export class SurfacePolicy {
    #environment;
    #config;
    #masks = new Map();
    #syncing = false;
    constructor(environment, config) {
        this.#environment = environment;
        this.#config = config;
    }
    /** Bring one Agent's mask in line with its preset and visible tools. */
    reconcile(agent) {
        this.#exclusive(() => { this.#apply(agent); });
    }
    /** Bring every live Agent's mask in line; called when the registry changes. */
    reconcileAll() {
        this.#exclusive(() => {
            for (const agent of this.#environment.liveAgents())
                this.#apply(agent);
        });
    }
    /** Drop one Agent's mask when it is disposed. */
    forget(agent) {
        this.#exclusive(() => {
            const current = this.#masks.get(agent);
            if (current === undefined)
                return;
            this.#masks.delete(agent);
            current.dispose();
        });
    }
    /** Drop every mask this policy owns. */
    dispose() {
        this.#exclusive(() => {
            for (const [agent, mask] of [...this.#masks]) {
                this.#masks.delete(agent);
                mask.dispose();
            }
        });
    }
    /** Run one reconciliation; nested calls are dropped rather than queued. */
    #exclusive(operation) {
        // `restrict()` and its disposal both announce a tool-registry change, which
        // re-enters the caller; the mask already in flight is the authoritative one.
        if (this.#syncing)
            return;
        this.#syncing = true;
        try {
            operation();
        }
        finally {
            this.#syncing = false;
        }
    }
    #apply(agent) {
        const composed = this.#environment.composedPreset(agent) === this.#config.presetId;
        const allow = composed
            ? this.#environment.visibleToolNames(agent)
                .filter(name => name.startsWith(this.#config.toolPrefix))
                .sort()
            : [];
        const signature = allow.join(',');
        const current = this.#masks.get(agent);
        if (current?.signature === signature)
            return;
        if (current !== undefined) {
            this.#masks.delete(agent);
            current.dispose();
        }
        // An empty list means this server's tools are not registered yet: masking
        // now would hide every inherited tool, so wait for the registry change.
        if (signature === '')
            return;
        this.#masks.set(agent, { signature, dispose: agent.ctx.tools.restrict({ allow }) });
    }
}
