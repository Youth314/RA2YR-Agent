/** Root policy replacement: session creation cwd is not the learning write root. */
import { resolveConfig } from '@deepseek-ai/cordis';
import { SandboxPolicyService } from '@deepseek-ai/dsh-sandbox-policy';
import { learningWorkspace } from "./learning.js";
export class LearningSandboxPolicy extends SandboxPolicyService {
    reviewSessions = new Set();
    presetIds = new Set(['ra2yr', 'ra2yr-host']);
    /** Update the shared set in place so Cordis service views see the same targets. */
    setPresetIds(ids) {
        this.presetIds.clear();
        for (const id of ids)
            if (id !== '')
                this.presetIds.add(id);
    }
    setReview(session, review) {
        if (review)
            this.reviewSessions.add(String(session.id));
        else
            this.reviewSessions.delete(String(session.id));
    }
    resolve(request = {}) {
        const base = super.resolve(request);
        const session = request.session;
        if (session === undefined)
            return base;
        const preset = this.ctx.sessionProjections.stateOf(session, 'agentPreset');
        if (preset == null || !this.presetIds.has(preset))
            return base;
        const workspace = learningWorkspace();
        const standing = super.resolve({ session });
        // Explicit overrides, old permission grants and immutable header.cwd cannot
        // widen these presets. Missing initialization never becomes a writable cwd.
        return {
            ...base,
            mode: workspace.root !== undefined && this.reviewSessions.has(String(session.id))
                ? (base.mode === 'read-only' || standing.mode === 'read-only' ? 'read-only' : 'workspace-write') : 'read-only',
            workspaceRoot: workspace.root ?? base.workspaceRoot,
        };
    }
}
/** Resolve the disabled deployment row through Loader's normal expression/schema path. */
export default class DeploymentLearningSandboxPolicy extends LearningSandboxPolicy {
    static inject = [...SandboxPolicyService.inject, 'loader'];
    constructor(ctx) {
        const owner = ctx.fiber.entry;
        const originals = [...ctx.loader.entries()].filter(entry => entry.options.id === 'sandbox-policy' && entry.parent.tree === owner?.parent.tree);
        const original = originals[0];
        if (originals.length !== 1 || original?.options.disabled !== true
            || original.options.name !== '@deepseek-ai/dsh-sandbox-policy') {
            throw new Error('Learning sandbox requires one disabled original sandbox-policy deployment row');
        }
        const raw = original.options.config ?? {};
        const resolved = ctx.waterfall(ctx.fiber, 'internal/config', raw, () => raw);
        super(ctx, resolveConfig({ ...ctx.fiber.runtime, Config: SandboxPolicyService.Config }, resolved));
    }
}
