/**
 * Narrow inherited tools by role, without naming Agent-owned registrations.
 *
 * The caller supplies the parent scope's view, which is unaffected by this
 * Agent's mask. Own tools remain the responsibility of the dispatch guard.
 *
 * @module dsh-ra2yr-agent/policy
 */
import { HOST_MAINTENANCE_TOOLS, PLAYER_READ_TOOLS } from './learning.ts'

export interface MaskScope {
  restrict(filter: { allow?: readonly string[]; deny?: readonly string[] }): () => void
}

export interface MaskAgent {
  readonly ctx: { readonly tools: MaskScope }
}

export interface PolicyEnvironment<A extends MaskAgent> {
  composedPreset(agent: A): string | undefined
  /** Parent scope tools only: never include this Agent's own registrations. */
  inheritedToolNames(agent: A): readonly string[]
  liveAgents(): readonly A[]
}

export interface PolicyConfig {
  readonly playerPresetId: string
  readonly hostPresetId: string
  readonly toolPrefix: string
}

const PLAYER_TOOLS = new Set(['send_message', ...PLAYER_READ_TOOLS])
const HOST_TOOLS = new Set(['send_message', ...HOST_MAINTENANCE_TOOLS])

interface AppliedMask {
  readonly signature: string
  readonly dispose: () => void
}

export class SurfacePolicy<A extends MaskAgent> {
  readonly #environment: PolicyEnvironment<A>
  readonly #config: PolicyConfig
  readonly #masks = new Map<A, AppliedMask>()
  #syncing = false

  constructor(environment: PolicyEnvironment<A>, config: PolicyConfig) {
    this.#environment = environment
    this.#config = config
  }

  reconcile(agent: A): void {
    this.#exclusive(() => { this.#apply(agent) })
  }

  reconcileAll(): void {
    this.#exclusive(() => {
      for (const agent of this.#environment.liveAgents()) this.#apply(agent)
    })
  }

  forget(agent: A): void {
    this.#exclusive(() => {
      const current = this.#masks.get(agent)
      this.#masks.delete(agent)
      current?.dispose()
    })
  }

  dispose(): void {
    this.#exclusive(() => {
      for (const agent of [...this.#masks.keys()]) {
        const current = this.#masks.get(agent)
        this.#masks.delete(agent)
        current?.dispose()
      }
    })
  }

  #exclusive(operation: () => void): void {
    // Registry effects re-enter through tools/change; the outer replacement
    // owns that transaction and emits no unmasked intermediate view.
    if (this.#syncing) return
    this.#syncing = true
    try {
      operation()
    } finally {
      this.#syncing = false
    }
  }

  #apply(agent: A): void {
    const current = this.#masks.get(agent)
    const preset = this.#environment.composedPreset(agent)
    const allowed = preset === this.#config.hostPresetId ? HOST_TOOLS
      : preset === this.#config.playerPresetId ? PLAYER_TOOLS : undefined
    if (allowed === undefined) {
      this.#masks.delete(agent)
      current?.dispose()
      return
    }
    const allow = [...new Set(this.#environment.inheritedToolNames(agent))]
      .filter(name => name.startsWith(this.#config.toolPrefix) || allowed.has(name))
      .sort()
    const signature = allow.join(',')
    if (current?.signature === signature) return
    // Even an empty inherited surface receives an empty allow mask, rather
    // than exposing arbitrary tools while the MCP catalog is still arriving.
    // Install first: a failure keeps the old restriction and propagates. The
    // first pre-step also reconciles, so no request silently falls back open.
    const dispose = agent.ctx.tools.restrict({ allow })
    this.#masks.set(agent, { signature, dispose })
    current?.dispose()
  }
}
