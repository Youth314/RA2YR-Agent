/**
 * Narrow inherited tools without naming Agent-owned registrations.
 *
 * The caller supplies the parent scope's view, which is unaffected by this
 * Agent's mask. Own tools remain the responsibility of the dispatch guard.
 *
 * @module dsh-ra2yr-agent/policy
 */
import { BATTLE_READ_TOOLS, REVIEW_TOOLS } from './learning.ts'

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
  readonly presetIds: readonly string[]
  readonly toolPrefix: string
}

const PRESERVED_INHERITED_TOOLS = new Set(['send_message', 'spawn_player', ...BATTLE_READ_TOOLS])

interface AppliedMask {
  readonly signature: string
  readonly kind: 'battle' | 'review'
  readonly dispose: () => void
}

export class SurfacePolicy<A extends MaskAgent> {
  readonly #environment: PolicyEnvironment<A>
  readonly #config: PolicyConfig
  readonly #masks = new Map<A, AppliedMask>()
  readonly #released = new Set<A>()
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

  release(agent: A): void {
    this.#exclusive(() => {
      const wasReleased = this.#released.has(agent)
      this.#released.add(agent)
      try {
        this.#apply(agent)
      } catch (error) {
        if (!wasReleased) this.#released.delete(agent)
        throw error
      }
    })
  }

  restore(agent: A): void {
    this.#exclusive(() => {
      if (!this.#released.delete(agent)) return
      try {
        this.#apply(agent)
      } catch (error) {
        this.#released.add(agent)
        throw error
      }
    })
  }

  isReleased(agent: A): boolean {
    return this.#released.has(agent)
  }

  forget(agent: A): void {
    this.#exclusive(() => {
      this.#released.delete(agent)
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
      this.#released.clear()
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
    if (preset === undefined || !this.#config.presetIds.includes(preset)) {
      this.#released.delete(agent)
      this.#masks.delete(agent)
      current?.dispose()
      return
    }
    const kind = this.#released.has(agent) ? 'review' : 'battle'
    const allow = [...new Set(this.#environment.inheritedToolNames(agent))]
      .filter(name => kind === 'review' ? REVIEW_TOOLS.has(name)
        : name.startsWith(this.#config.toolPrefix) || PRESERVED_INHERITED_TOOLS.has(name))
      .sort()
    const signature = allow.join(',')
    if (current?.kind === kind && current.signature === signature) return
    // Even an empty inherited surface receives an empty allow mask, rather
    // than exposing arbitrary tools while the MCP catalog is still arriving.
    // Install first: a failure keeps the old restriction and propagates. The
    // first pre-step also reconciles, so no request silently falls back open.
    const dispose = agent.ctx.tools.restrict({ allow })
    this.#masks.set(agent, { signature, kind, dispose })
    current?.dispose()
  }
}
