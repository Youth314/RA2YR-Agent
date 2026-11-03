/**
 * Narrow inherited tools by role, without naming Agent-owned registrations.
 *
 * The caller supplies the parent scope's view, which is unaffected by this
 * Agent's mask. Own tools remain the responsibility of the dispatch guard.
 *
 * @module dsh-ra2yr-agent/policy
 */
import { HOST_MAINTENANCE_TOOLS, PLAYER_READ_TOOLS } from "./learning.js";
const PLAYER_TOOLS = new Set(['send_message', ...PLAYER_READ_TOOLS]);
const HOST_TOOLS = new Set(['send_message', ...HOST_MAINTENANCE_TOOLS]);
export class SurfacePolicy {
    #environment;
    #config;
    #masks = new Map();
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
    forget(agent) {
        this.#exclusive(() => {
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
        const allowed = preset === this.#config.hostPresetId ? HOST_TOOLS
            : preset === this.#config.playerPresetId ? PLAYER_TOOLS : undefined;
        if (allowed === undefined) {
            this.#masks.delete(agent);
            current?.dispose();
            return;
        }
        const allow = [...new Set(this.#environment.inheritedToolNames(agent))]
            .filter(name => name.startsWith(this.#config.toolPrefix) || allowed.has(name))
            .sort();
        const signature = allow.join(',');
        if (current?.signature === signature)
            return;
        // Even an empty inherited surface receives an empty allow mask, rather
        // than exposing arbitrary tools while the MCP catalog is still arriving.
        // Install first: a failure keeps the old restriction and propagates. The
        // first pre-step also reconciles, so no request silently falls back open.
        const dispose = agent.ctx.tools.restrict({ allow });
        this.#masks.set(agent, { signature, dispose });
        current?.dispose();
    }
}
