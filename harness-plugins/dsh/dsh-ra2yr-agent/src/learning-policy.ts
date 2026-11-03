/** Root policy replacement: session creation cwd is not the learning write root. */
import { resolveConfig, type Context } from '@deepseek-ai/cordis'
import type {} from '@deepseek-ai/cordis-plugin-loader'
import { SandboxPolicyService, type SandboxPolicyRequest, type Config } from '@deepseek-ai/dsh-sandbox-policy'
import type { SandboxExecutionPolicy } from '@deepseek-ai/dsh-sandbox'
import type { Session } from '@deepseek-ai/dsh-session'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-session-projection'
import { learningWorkspace } from './learning.ts'

export class LearningSandboxPolicy extends SandboxPolicyService {
  private readonly reviewSessions = new Set<string>()
  private readonly presetIds = new Set(['ra2yr', 'ra2yr-host'])

  /** Update the shared set in place so Cordis service views see the same targets. */
  setPresetIds(ids: readonly string[]): void {
    this.presetIds.clear()
    for (const id of ids) if (id !== '') this.presetIds.add(id)
  }

  setReview(session: Session, review: boolean): void {
    if (review) this.reviewSessions.add(String(session.id))
    else this.reviewSessions.delete(String(session.id))
  }

  override resolve(request: SandboxPolicyRequest = {}): SandboxExecutionPolicy {
    const base = super.resolve(request)
    const session = request.session
    if (session === undefined) return base
    const preset = this.ctx.sessionProjections.stateOf(session, 'agentPreset')
    if (preset == null || !this.presetIds.has(preset)) return base
    const workspace = learningWorkspace()
    const standing = super.resolve({ session })
    // Explicit overrides, old permission grants and immutable header.cwd cannot
    // widen these presets. Missing initialization never becomes a writable cwd.
    return {
      ...base,
      mode: workspace.root !== undefined && this.reviewSessions.has(String(session.id))
        ? (base.mode === 'read-only' || standing.mode === 'read-only' ? 'read-only' : 'workspace-write') : 'read-only',
      workspaceRoot: workspace.root ?? base.workspaceRoot,
    }
  }
}

/** Resolve the disabled deployment row through Loader's normal expression/schema path. */
export default class DeploymentLearningSandboxPolicy extends LearningSandboxPolicy {
  static override inject = [...SandboxPolicyService.inject, 'loader']

  constructor(ctx: Context) {
    const owner = ctx.fiber.entry
    const originals = [...ctx.loader.entries()].filter(entry =>
      entry.options.id === 'sandbox-policy' && entry.parent.tree === owner?.parent.tree)
    const original = originals[0]
    if (originals.length !== 1 || original?.options.disabled !== true
        || original.options.name !== '@deepseek-ai/dsh-sandbox-policy') {
      throw new Error('Learning sandbox requires one disabled original sandbox-policy deployment row')
    }
    const raw: unknown = original.options.config ?? {}
    const resolved: unknown = ctx.waterfall(ctx.fiber, 'internal/config', raw, () => raw)
    super(ctx, resolveConfig({ ...ctx.fiber.runtime!, Config: SandboxPolicyService.Config }, resolved) as Config)
  }
}
