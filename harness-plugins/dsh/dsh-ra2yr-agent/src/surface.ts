/**
 * Narrow a battle Agent's inherited tool set to this server's own tools.
 *
 * The preset that composes this server decides which tools EXIST; this row
 * decides which inherited tools one of its Agents keeps. `ctx.tools.restrict()`
 * is the registry's own per-scope filter: masked tools leave the prompt, the
 * lookup and the dispatch table, so they become indistinguishable from tools
 * that were never registered.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only trigger: a rebind announces `agent-preset/selected`, and
 * `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent/surface
 */

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-tools'
import z from '@deepseek-ai/schemastery'
import { SurfacePolicy } from './policy.ts'

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-surface'

/** Services the mask is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents']

/** Resolved plugin config. */
export interface Config {
  /** Preset whose Agents keep only this server's tools. */
  presetId: string
  /** Model-facing name prefix that identifies this server's tools. */
  toolPrefix: string
}

/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
  presetId: z.string().default('ra2yr'),
  toolPrefix: z.string().default('mcp__ra2yr__'),
}) as unknown as z<Partial<Config>, Config>

/** Minimal read contract for the live preset registry. */
interface AgentPresetLookup {
  composedPreset(ctx: Context): string | undefined
}

/**
 * Keep a preset's Agents on this server's tools and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity and the tool-name prefix that survives.
 */
export function apply(ctx: Context, config: Config): void {
  const policy = new SurfacePolicy<Agent>({
    composedPreset: agent => (ctx.get('agentPresets') as AgentPresetLookup | undefined)?.composedPreset(agent.ctx),
    visibleToolNames: agent => ctx.tools.schemas(agent).map(tool => tool.name),
    liveAgents: () => ctx.agents.list(),
  }, config)

  ctx.on('agent/created', ({ agent }): undefined => {
    policy.reconcile(agent)
    return undefined
  })
  ctx.on('agent-preset/selected', (): undefined => {
    policy.reconcileAll()
    return undefined
  })
  ctx.on('tools/change', (): undefined => {
    policy.reconcileAll()
    return undefined
  })
  ctx.on('agent/disposed', ({ agent }): undefined => {
    policy.forget(agent)
    return undefined
  })
  ctx.effect(() => () => { policy.dispose() }, 'ra2yr-surface.masks')
}
