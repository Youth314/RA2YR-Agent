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
 * @module dsh-ra2yr-agent
 */

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-system-prompt'
import type {} from '@deepseek-ai/dsh-tools'
import z from '@deepseek-ai/schemastery'
import { defaultRepoRoot, readStatus, resolveConfigPath } from './config-surface.ts'
import { SurfacePolicy } from './policy.ts'
import { DEFAULT_KEPT_SECTIONS, selectSections } from './sections.ts'

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-agent'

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
  /** Checkout root used to locate `config/game-runtime.local.json`; empty resolves it from this module. */
  repoRoot: string
}

/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
  presetId: z.string().default('ra2yr'),
  toolPrefix: z.string().default('mcp__ra2yr__'),
  keepSections: z.array(String).default([...DEFAULT_KEPT_SECTIONS]),
  repoRoot: z.string().default(''),
}) as unknown as z<Partial<Config>, Config>

/** Absolute path of the client RPC channel this bundle owns. */
const CONFIG_CHANNEL = '/api/ra2yr-config'

/** Endpoint the settings page calls for one read-only snapshot. */
const STATUS_METHOD = 'ra2yr-config/status'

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
  ctx.effect(() => () => { policy.dispose() }, 'ra2yr-agent.masks')

  // Sections are registered by the plugins that own them, so a battle turn
  // narrows them here; the tool mask above cannot reach this registry.
  ctx.on('system-prompt/assemble', async (_assembly, context, next) => {
    const agent = context.agent
    if (agent === undefined || composed(agent) !== config.presetId) return next()
    const upstream = await next()
    return { ...upstream, sections: selectSections(upstream.sections, config.keepSections) }
  })

  // The settings page reads through DSH's authenticated /api bridge: a route
  // here inherits the browser session auth the carrier already enforces, so the
  // page needs no separate credential and no Remote code generation.
  ctx.inject(['connection'], (scoped) => {
    scoped.effect(() => scoped.connection.fetch.register({
      path: `${CONFIG_CHANNEL}/status`,
      methods: ['POST'],
      requestBody: 'buffered',
      fetch: (request) => configStatusResponse(request, config.repoRoot),
    }), 'ra2yr-agent: config status route')
  })
}

/** One RPC reply in the Connection envelope; failures stay JSON too. */
function reply(rpcId: string, result: unknown): Response {
  return Response.json({ type: 'server-response', rpcId, result })
}

/**
 * Answer one status request.
 * @param request - the authenticated POST the carrier already admitted.
 * @param repoRoot - configured checkout root, or empty for this module's own.
 * @returns the envelope response, or a bare 4xx for a malformed call.
 */
async function configStatusResponse(request: Request, repoRoot: string): Promise<Response> {
  if (request.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase() !== 'application/json') {
    return new Response('content type must be application/json', { status: 415 })
  }
  let body: unknown
  try {
    body = await request.json()
  } catch {
    return new Response('invalid JSON', { status: 400 })
  }
  const envelope = body as { type?: unknown; rpcId?: unknown; method?: unknown }
  if (envelope?.type !== 'client-request' || envelope.method !== STATUS_METHOD
    || typeof envelope.rpcId !== 'string') {
    return new Response('invalid RPC envelope', { status: 400 })
  }
  try {
    const resolved = resolveConfigPath(repoRoot === '' ? defaultRepoRoot() : repoRoot)
    return reply(envelope.rpcId, { ok: true, value: readStatus(resolved.path, resolved.origin) })
  } catch (error: unknown) {
    return reply(envelope.rpcId, {
      ok: false,
      error: { code: 'internal', message: error instanceof Error ? error.message : String(error), details: {} },
    })
  }
}
