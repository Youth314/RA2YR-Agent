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

import { join } from 'node:path'

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-system-prompt'
import type {} from '@deepseek-ai/dsh-tools'
import z from '@deepseek-ai/schemastery'
import { ConfigConflictError, defaultRepoRoot, prepareMode, readStatus, resolveConfigPath, saveConfig } from './config-surface.ts'
import { type ConfigIssue, validateConfig } from './config-validate.ts'
import { type PreparePlan, PrepareRunner } from './prepare-runner.ts'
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

/** Endpoint the settings page calls to replace the file. */
const SAVE_METHOD = 'ra2yr-config/save'

/** Endpoint that starts one preparation job. */
const PREPARE_METHOD = 'ra2yr-config/prepare'

/** Endpoint the page polls for the preparation job. */
const PREPARE_STATUS_METHOD = 'ra2yr-config/prepare-status'

/** Hard cap for one preparation run; hashing large artifacts is slow. */
const PREPARE_TIMEOUT_MS = 600_000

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
    for (const method of [STATUS_METHOD, SAVE_METHOD, PREPARE_METHOD, PREPARE_STATUS_METHOD]) {
      scoped.effect(() => scoped.connection.fetch.register({
        path: `${CONFIG_CHANNEL}/${method.slice('ra2yr-config/'.length)}`,
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: (request) => configResponse(request, config.repoRoot, method),
      }), `ra2yr-agent: config ${method} route`)
    }
  })
  ctx.effect(() => () => { runner.dispose() }, 'ra2yr-agent: prepare runner')
}

/** One RPC reply in the Connection envelope; failures stay JSON too. */
function reply(rpcId: string, result: unknown): Response {
  return Response.json({ type: 'server-response', rpcId, result })
}

/**
 * Answer one configuration request.
 * @param request - the authenticated POST the carrier already admitted.
 * @param repoRoot - configured checkout root, or empty for this module's own.
 * @param method - endpoint this route owns.
 * @returns the envelope response, or a bare 4xx for a malformed call.
 */
async function configResponse(request: Request, repoRoot: string, method: string): Promise<Response> {
  if (request.headers.get('content-type')?.split(';', 1)[0]?.trim().toLowerCase() !== 'application/json') {
    return new Response('content type must be application/json', { status: 415 })
  }
  let body: unknown
  try {
    body = await request.json()
  } catch {
    return new Response('invalid JSON', { status: 400 })
  }
  const envelope = body as { type?: unknown; rpcId?: unknown; method?: unknown; payload?: unknown }
  if (envelope?.type !== 'client-request' || envelope.method !== method
    || typeof envelope.rpcId !== 'string') {
    return new Response('invalid RPC envelope', { status: 400 })
  }
  const resolved = resolveConfigPath(repoRoot === '' ? defaultRepoRoot() : repoRoot)
  try {
    if (method === STATUS_METHOD) {
      return reply(envelope.rpcId, { ok: true, value: readStatus(resolved.path, resolved.origin) })
    }
    if (method === PREPARE_STATUS_METHOD) {
      return reply(envelope.rpcId, { ok: true, value: runner.snapshot() })
    }
    if (method === PREPARE_METHOD) {
      return reply(envelope.rpcId, prepareReply(
        resolved.path, repoRoot === '' ? defaultRepoRoot() : repoRoot,
      ))
    }
    return reply(envelope.rpcId, saveReply(resolved.path, envelope.payload))
  } catch (error: unknown) {
    if (error instanceof ConfigConflictError) {
      return reply(envelope.rpcId, {
        ok: false,
        error: {
          code: 'game-runtime/conflict',
          message: error.message,
          details: { expected: error.expected, actual: error.actual },
        },
      })
    }
    return reply(envelope.rpcId, {
      ok: false,
      error: { code: 'internal', message: error instanceof Error ? error.message : String(error), details: {} },
    })
  }
}

/** Reject one save attempt with the issues that blocked it. */
function invalid(issues: ConfigIssue[]): Record<string, unknown> {
  return {
    ok: false,
    error: {
      code: 'game-runtime/invalid',
      message: '配置未通过校验',
      details: { issues: issues.filter(issue => issue.severity === 'error') },
    },
  }
}

/**
 * Validate and persist one draft.
 * @param configPath - absolute config path.
 * @param payload - `{ content, baseRevision }` from the page.
 * @returns the RPC result: saved value, invalid issues, or an internal failure.
 */
function saveReply(configPath: string, payload: unknown): Record<string, unknown> {
  const draft = payload as { content?: unknown; baseRevision?: unknown } | null
  if (typeof draft !== 'object' || draft === null) {
    return { ok: false, error: { code: 'gateway/bad-request', message: '缺少请求内容', details: {} } }
  }
  const { content, baseRevision } = draft
  if (typeof content !== 'object' || content === null || Array.isArray(content)) {
    return { ok: false, error: { code: 'gateway/bad-request', message: 'content 必须是对象', details: {} } }
  }
  if (baseRevision !== null && typeof baseRevision !== 'string') {
    return { ok: false, error: { code: 'gateway/bad-request', message: 'baseRevision 必须是字符串或 null', details: {} } }
  }
  const issues = validateConfig(content)
  if (issues.some(issue => issue.severity === 'error')) return invalid(issues)
  const saved = saveConfig(configPath, baseRevision, content as Record<string, unknown>)
  return {
    ok: true,
    value: {
      revision: saved.revision,
      previousRevision: saved.previousRevision,
      prepare: prepareMode(content as Record<string, unknown>),
      issues,
    },
  }
}

/** One preparation job per host, shared by every page that asks. */
const runner = new PrepareRunner()

/**
 * Start a preparation run against the file on disk.
 * @param configPath - absolute config path.
 * @param repoRoot - checkout root holding `scripts/prepare_game.py`.
 * @returns the job snapshot, or a refusal when the config cannot be prepared.
 */
function prepareReply(configPath: string, repoRoot: string): Record<string, unknown> {
  const status = readStatus(configPath, 'default')
  if (status.content === null) {
    return {
      ok: false,
      error: { code: 'game-runtime/not-ready', message: '配置不可读取，无法准备', details: {} },
    }
  }
  const { mode, reason } = prepareMode(status.content)
  if (mode === 'blocked' || reason !== null) {
    return {
      ok: false,
      error: {
        code: 'game-runtime/not-ready',
        message: reason ?? '当前状态无法准备',
        details: { mode },
      },
    }
  }
  const python = process.env.RA2YR_PYTHON ?? 'python3'
  const plan: PreparePlan = {
    command: [python, join(repoRoot, 'scripts', 'prepare_game.py'), '--config', configPath,
      ...(mode === 'update' ? ['--update'] : [])],
    cwd: repoRoot,
    timeoutMs: PREPARE_TIMEOUT_MS,
  }
  const accepted = runner.start(plan)
  return { ok: true, value: { accepted, mode, job: runner.snapshot() } }
}
