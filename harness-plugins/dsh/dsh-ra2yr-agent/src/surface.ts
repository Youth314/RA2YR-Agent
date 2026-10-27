/**
 * Narrow what a battle Agent can see: its inherited tools and its system prompt.
 *
 * The preset that composes this server decides which tools EXIST and which
 * persona text the Agent carries; this row decides what reaches that Agent's
 * requests. Two registries are narrowed separately because they are separate:
 * `ctx.tools.restrict()` filters the tool layer, while prompt sections are
 * contributed by their own rows and are filtered in the assembly waterfall.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only tool trigger: a rebind announces `agent-preset/selected`,
 * and `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent/surface
 */

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-system-prompt'
import type {} from '@deepseek-ai/dsh-tools'
import z from '@deepseek-ai/schemastery'
import { SurfacePolicy } from './policy.ts'
import { DEFAULT_KEPT_SECTIONS, selectSections } from './sections.ts'

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-surface'

/** Services the narrowing is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents']

/** Resolved plugin config. */
export interface Config {
  /** Preset whose Agents keep only this server's tools and sections. */
  presetId: string
  /** Model-facing name prefix that identifies this server's tools. */
  toolPrefix: string
  /** Exact system-prompt section names this preset's Agents may carry. */
  keepSections: string[]
}

/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
  presetId: z.string().default('ra2yr'),
  toolPrefix: z.string().default('mcp__ra2yr__'),
  keepSections: z.array(String).default([...DEFAULT_KEPT_SECTIONS]),
}) as unknown as z<Partial<Config>, Config>

/** Minimal read contract for the live preset registry. */
interface AgentPresetLookup {
  composedPreset(ctx: Context): string | undefined
}

/**
 * Keep a preset's Agents on this server's tools and sections, and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity, surviving tool prefix and section names.
 */
export function apply(ctx: Context, config: Config): void {
  const composed = (agent: Agent): string | undefined =>
    (ctx.get('agentPresets') as AgentPresetLookup | undefined)?.composedPreset(agent.ctx)

  const policy = new SurfacePolicy<Agent>({
    composedPreset: composed,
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

  // Sections are registered by the plugins that own them, so a battle turn
  // narrows them here; the tool mask above cannot reach this registry.
  ctx.on('system-prompt/assemble', async (_assembly, context, next) => {
    const agent = context.agent
    if (agent === undefined || composed(agent) !== config.presetId) return next()
    const upstream = await next()
    return { ...upstream, sections: selectSections(upstream.sections, config.keepSections) }
  })
}
