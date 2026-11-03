/** Root policy replacement: session creation cwd is not the learning write root. */
import { type Context } from '@deepseek-ai/cordis';
import { SandboxPolicyService, type SandboxPolicyRequest } from '@deepseek-ai/dsh-sandbox-policy';
import type { SandboxExecutionPolicy } from '@deepseek-ai/dsh-sandbox';
import type { Session } from '@deepseek-ai/dsh-session';
export declare class LearningSandboxPolicy extends SandboxPolicyService {
    private readonly reviewSessions;
    private readonly presetIds;
    /** Update the shared set in place so Cordis service views see the same targets. */
    setPresetIds(ids: readonly string[]): void;
    setReview(session: Session, review: boolean): void;
    resolve(request?: SandboxPolicyRequest): SandboxExecutionPolicy;
}
/** Resolve the disabled deployment row through Loader's normal expression/schema path. */
export default class DeploymentLearningSandboxPolicy extends LearningSandboxPolicy {
    static inject: string[];
    constructor(ctx: Context);
}
