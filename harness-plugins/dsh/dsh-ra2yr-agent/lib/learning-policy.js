/** Root policy replacement: session creation cwd is not the learning write root. */
import { resolveConfig } from '@deepseek-ai/cordis';
import { SandboxPolicyService } from '@deepseek-ai/dsh-sandbox-policy';
import { learningWorkspace } from "./learning.js";
export class LearningSandboxPolicy extends SandboxPolicyService {
    /** Only the host maintains the checkout; players stay read-only. */
    playerPresetId = 'ra2yr';
    hostPresetId = 'ra2yr-host';
    /** Update the role ids in place so Cordis service views see the same targets. */
    setRoleIds(player, host) {
        this.playerPresetId = player;
        this.hostPresetId = host;
    }
    resolve(request = {}) {
        const base = super.resolve(request);
        const session = request.session;
        if (session === undefined)
            return base;
        const preset = this.ctx.sessionProjections.stateOf(session, 'agentPreset');
        const host = preset === this.hostPresetId;
        if (preset !== this.playerPresetId && !host)
            return base;
        const workspace = learningWorkspace();
        const standing = super.resolve({ session });
        // Explicit overrides, old permission grants and immutable header.cwd cannot
        // widen these presets. Missing initialization never becomes a writable cwd.
        const writable = host && workspace.root !== undefined
            && base.mode !== 'read-only' && standing.mode !== 'read-only';
        return {
            ...base,
            mode: writable ? 'workspace-write' : 'read-only',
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
