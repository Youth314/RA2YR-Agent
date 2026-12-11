/**
 * Which tools the single game preset may keep from its inherited surface.
 *
 * The preset mounts its own tool rows, but an agent also inherits every tool
 * registered at the profile root (CodeGraph, skills, subagent control, image
 * generation...). Restrictions filter that inherited surface by exact name, so
 * this list names the preset's own tools and its MCP namespace.
 *
 * @module dsh-ra2yr-agent/tool-mask
 */

/** Model-facing prefix of this server's tools. */
export const TOOL_PREFIX = 'mcp__ra2yr__'

/** Tools mounted inside the preset itself. */
export const PRESET_TOOL_NAMES: readonly string[] = [
  'read',
  'read_image',
  'write',
  'edit',
  'glob',
  'grep',
  'bash',
  'job_output',
  'job_list',
  'job_kill',
  'web_search',
  'web_fetch',
]

/**
 * Keep the preset's own tools and this server's namespace, drop the rest.
 * @param names - tools visible to the preset's parent scope.
 * @returns the exact allow list, sorted for a stable signature.
 */
export function maskAllow(names: readonly string[]): string[] {
  const mounted = new Set(PRESET_TOOL_NAMES)
  const allow = new Set<string>()
  for (const name of names) {
    if (mounted.has(name) || name.startsWith(TOOL_PREFIX)) allow.add(name)
  }
  return [...allow].sort()
}

/** What a restriction needs from the surrounding registries. */
export interface MaskEnvironment<A extends object> {
  /** Preset that receives a mask; every other Agent is left alone. */
  readonly presetId: string
  /** Preset an Agent composes, or undefined before one is chosen. */
  composed(agent: A): string | undefined
  /** Tools visible to the Agent's parent scope. */
  inheritedToolNames(agent: A): readonly string[]
  /** Install a restriction at the Agent scope; returns its disposer. */
  restrict(agent: A, allow: readonly string[]): () => void
  /** Report a failed reconcile without aborting Agent creation. */
  warn(message: string, error: unknown): void
}

/**
 * Keep the preset's Agents restricted to the preset's own tools.
 *
 * `restrict()` re-emits `tools/change`, so a listener that reconciles on that
 * event re-enters itself before the new mask is recorded. One reconcile runs at
 * a time; an event raised by the restriction itself is absorbed, and the outer
 * `reconcileAll` still visits every Agent.
 */
export class PresetToolMask<A extends object> {
  readonly #environment: MaskEnvironment<A>
  readonly #masks = new Map<A, { signature: string; dispose: () => void }>()
  #reconciling = false

  constructor(environment: MaskEnvironment<A>) {
    this.#environment = environment
  }

  /** Bring one Agent's restriction in line with its current inherited tools. */
  reconcile(agent: A): void {
    if (this.#reconciling) return
    this.#reconciling = true
    try {
      this.#apply(agent)
    }
    catch (error) {
      this.#environment.warn('ra2yr: inherited-tool mask failed', error)
    }
    finally {
      this.#reconciling = false
    }
  }

  /** Reconcile every live Agent; safe to call from a registry event. */
  reconcileAll(agents: readonly A[]): void {
    for (const agent of agents) this.reconcile(agent)
  }

  /** Drop one Agent's restriction; leaving the preset removes it immediately. */
  forget(agent: A): void {
    const current = this.#masks.get(agent)
    this.#masks.delete(agent)
    current?.dispose()
  }

  /** Release every installed restriction. */
  dispose(): void {
    for (const current of this.#masks.values()) current.dispose()
    this.#masks.clear()
  }

  #apply(agent: A): void {
    const environment = this.#environment
    if (environment.composed(agent) !== environment.presetId) {
      this.forget(agent)
      return
    }
    const allow = maskAllow(environment.inheritedToolNames(agent))
    // The preset scope may not have contributed its tools yet; a later
    // tools/change re-runs this instead of installing an empty mask.
    if (allow.length === 0) return
    const signature = allow.join(',')
    const current = this.#masks.get(agent)
    if (current?.signature === signature) return
    const dispose = environment.restrict(agent, allow)
    this.#masks.set(agent, { signature, dispose })
    current?.dispose()
  }
}
