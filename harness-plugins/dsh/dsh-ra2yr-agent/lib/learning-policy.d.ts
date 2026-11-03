/** Root policy replacement: session creation cwd is not the learning write root. */
import { type Context } from '@deepseek-ai/cordis';
import { SandboxPolicyService, type SandboxPolicyRequest } from '@deepseek-ai/dsh-sandbox-policy';
import type { SandboxExecutionPolicy } from '@deepseek-ai/dsh-sandbox';
export declare class LearningSandboxPolicy extends SandboxPolicyService {
    /** Only the host maintains the checkout; players stay read-only. */
    private playerPresetId;
    private hostPresetId;
    /** Update the role ids in place so Cordis service views see the same targets. */
    setRoleIds(player: string, host: string): void;
    resolve(request?: SandboxPolicyRequest): SandboxExecutionPolicy;
}
/** Resolve the disabled deployment row through Loader's normal expression/schema path. */
export default class DeploymentLearningSandboxPolicy extends LearningSandboxPolicy {
    static inject: string[];
    constructor(ctx: Context);
}
