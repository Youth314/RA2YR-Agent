/**
 * Narrow inherited tools without naming Agent-owned registrations.
 *
 * The caller supplies the parent scope's view, which is unaffected by this
 * Agent's mask. Own tools remain the responsibility of the dispatch guard.
 *
 * @module dsh-ra2yr-agent/policy
 */
import { BATTLE_READ_TOOLS, REVIEW_TOOLS } from "./learning.js";
const PRESERVED_INHERITED_TOOLS = new Set(['send_message', 'spawn_player', ...BATTLE_READ_TOOLS]);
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
    reconcile(agent) {
        this.#exclusive(() => { this.#apply(agent); });
    }
    reconcileAll() {
        this.#exclusive(() => {
            for (const agent of this.#environment.liveAgents())
                this.#apply(agent);
        });
    }
    release(agent) {
        this.#exclusive(() => {
            const wasReleased = this.#released.has(agent);
            this.#released.add(agent);
            try {
                this.#apply(agent);
            }
            catch (error) {
                if (!wasReleased)
                    this.#released.delete(agent);
                throw error;
            }
        });
    }
    restore(agent) {
        this.#exclusive(() => {
            if (!this.#released.delete(agent))
                return;
            try {
                this.#apply(agent);
            }
            catch (error) {
                this.#released.add(agent);
                throw error;
            }
        });
    }
    isReleased(agent) {
        return this.#released.has(agent);
    }
    forget(agent) {
        this.#exclusive(() => {
            this.#released.delete(agent);
            const current = this.#masks.get(agent);
            this.#masks.delete(agent);
            current?.dispose();
        });
    }
    dispose() {
        this.#exclusive(() => {
            for (const agent of [...this.#masks.keys()]) {
                const current = this.#masks.get(agent);
                this.#masks.delete(agent);
                current?.dispose();
            }
            this.#released.clear();
        });
    }
    #exclusive(operation) {
        // Registry effects re-enter through tools/change; the outer replacement
        // owns that transaction and emits no unmasked intermediate view.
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
        const current = this.#masks.get(agent);
        const preset = this.#environment.composedPreset(agent);
        if (preset === undefined || !this.#config.presetIds.includes(preset)) {
            this.#released.delete(agent);
            this.#masks.delete(agent);
            current?.dispose();
            return;
        }
        const kind = this.#released.has(agent) ? 'review' : 'battle';
        const allow = [...new Set(this.#environment.inheritedToolNames(agent))]
            .filter(name => kind === 'review' ? REVIEW_TOOLS.has(name)
            : name.startsWith(this.#config.toolPrefix) || PRESERVED_INHERITED_TOOLS.has(name))
            .sort();
        const signature = allow.join(',');
        if (current?.kind === kind && current.signature === signature)
            return;
        // Even an empty inherited surface receives an empty allow mask, rather
        // than exposing arbitrary tools while the MCP catalog is still arriving.
        // Install first: a failure keeps the old restriction and propagates. The
        // first pre-step also reconciles, so no request silently falls back open.
        const dispose = agent.ctx.tools.restrict({ allow });
        this.#masks.set(agent, { signature, kind, dispose });
        current?.dispose();
    }
}
