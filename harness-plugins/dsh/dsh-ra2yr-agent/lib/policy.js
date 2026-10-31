/**
 * Reconcile the tool mask of one preset's Agents.
 *
 * Kept free of harness imports so the reconcile rules can be tested without a
 * running agent: the caller supplies the preset lookup, the visible tool names
 * and the live Agent list.
 *
 * The mask is an allow list of this server's tools plus DSH's default
 * `send_message`, applied through each Agent's scope. `restrict()` only filters
 * what a scope INHERITS, so preset-local tools survive while every other
 * inherited tool disappears from the prompt, lookup and dispatch table. An
 * allow list also excludes tools that appear later, which a deny list would
 * silently admit.
 *
 * @module dsh-ra2yr-agent/policy
 */
const PRESERVED_INHERITED_TOOLS = new Set(['send_message']);
export class SurfacePolicy {
    #environment;
    #config;
    #masks = new Map();
    #released = new Set();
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
    /**
     * Lift one Agent's mask without forgetting the preset.
     *
     * Used when a finished battle session is granted the profile's editing tools:
     * the mask is the only thing hiding them, so disposing it re-exposes every
     * inherited tool and the harness reports the additions for the next request.
     */
    release(agent) {
        this.#exclusive(() => {
            const current = this.#masks.get(agent);
            if (current !== undefined) {
                this.#masks.delete(agent);
                current.dispose();
            }
            this.#released.add(agent);
            // With the battle mask gone the registry shows everything this preset
            // mounts; keep an allow list of the tools that are not this server's so
            // the game tools stay out of a review turn.
            const editing = this.#environment.visibleToolNames(agent)
                .filter(name => !name.startsWith(this.#config.toolPrefix))
                .sort();
            if (editing.length === 0)
                return;
            try {
                this.#masks.set(agent, {
                    signature: `allow:${editing.join(',')}`,
                    kind: 'review',
                    dispose: agent.ctx.tools.restrict({ allow: editing }),
                });
            }
            catch {
                // The registry changed between reading and applying; an unmasked Agent
                // is the safer half-state than a stale mask.
            }
        });
    }
    /** Put the mask back after a release. */
    restore(agent) {
        this.#exclusive(() => {
            if (!this.#released.delete(agent))
                return;
            this.#apply(agent);
        });
    }
    /** Whether this Agent currently runs without the mask. */
    isReleased(agent) {
        return this.#released.has(agent);
    }
    /** Drop one Agent's mask when it is disposed. */
    forget(agent) {
        this.#exclusive(() => {
            this.#released.delete(agent);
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
        // A released Agent keeps every inherited tool; re-masking it would undo the
        // grant on the next registry change.
        if (this.#released.has(agent))
            return;
        const current = this.#masks.get(agent);
        if (current?.kind === 'battle') {
            // While a battle mask is active the visible tools are exactly its allow
            // list, so an unchanged view means the registry did not move.
            const visible = [...this.#environment.visibleToolNames(agent)].sort();
            if (visible.join(',') === current.signature)
                return;
        }
        if (current !== undefined) {
            this.#masks.delete(agent);
            current.dispose();
        }
        // Read the registry only after dropping the previous mask: a review mask
        // hides this server's tools, so filtering the masked view would produce an
        // empty battle list and leave the Agent unmasked.
        const preset = this.#environment.composedPreset(agent);
        const composed = preset !== undefined && this.#config.presetIds.includes(preset);
        // `restrict()` resolves names against the GLOBAL registry. Preserve this
        // server's tools and DSH's globally registered default message tool; tools
        // registered inside the preset scope stay visible without being listed.
        const allow = composed
            ? this.#environment.visibleToolNames(agent)
                .filter(name => name.startsWith(this.#config.toolPrefix)
                || PRESERVED_INHERITED_TOOLS.has(name))
                .sort()
            : [];
        const signature = allow.join(',');
        // An empty list means this server's tools are not registered yet: masking
        // now would hide every inherited tool, so wait for the registry change.
        if (signature === '')
            return;
        try {
            this.#masks.set(agent, { signature, kind: 'battle', dispose: agent.ctx.tools.restrict({ allow }) });
        }
        catch {
            // A registry that moved between reading and applying leaves the Agent
            // unmasked, which is the safer half-state than a broken reconciliation.
        }
    }
}
