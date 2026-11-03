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

import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { commonSections, prepareFingerprint, prepareScope, prepareSections } from './prepare-scope.ts'

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { scopeOf, scopeParentOf } from '@deepseek-ai/dsh-scope'
import type {} from '@deepseek-ai/dsh-agent-preset-registry'
import type {} from '@deepseek-ai/dsh-client-connection'
import type {} from '@deepseek-ai/dsh-system-prompt'
import type {} from '@deepseek-ai/dsh-tools'
import z from '@deepseek-ai/schemastery'
import { ConfigConflictError, ConfigLocationError, MANIFEST_NAME, defaultRepoRoot,
  prepareMode, readStatus, resolveConfigPath, saveConfig,
  targetDirectories } from './config-surface.ts'
import { type ConfigIssue, validateConfig } from './config-validate.ts'
import { modeNotice, registerModeContext } from './mode.ts'
import { modeProjectionDefinition, modeState, recordAppliedMode, selectMode } from './mode-state.ts'
import type { Mode, ModeProjection } from './mode-types.ts'
import type { SessionId } from '@deepseek-ai/dsh-session/types'
import type {} from '@deepseek-ai/dsh-session-query'
import { MAP_METHODS, mapReply } from './map-rpc.ts'
import { type PreparePlan, PrepareRunner } from './prepare-runner.ts'
import { prepareStageOrder } from './prepare-progress.ts'
import { SurfacePolicy } from './policy.ts'
import { LearningSandboxPolicy } from './learning-policy.ts'
import { learningWorkspace, modeToolDenial } from './learning.ts'
import type {} from '@deepseek-ai/dsh-working-directory'
import { DEFAULT_KEPT_SECTIONS, selectSections } from './sections.ts'

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-agent'

/** Services the narrowing is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents', 'workingDirectory', 'sandboxPolicy',
  'sessions', 'sessionPersistence', 'sessionProjections', 'sessionQuery']

/** Resolved plugin config. */
export interface Config {
  /** Preset whose Agents keep only this server's tools and sections. */
  presetId: string
  /** Preset that only runs the match lifecycle. */
  hostPresetId: string
  /** Model-facing name prefix that identifies this server's tools. */
  toolPrefix: string
  /** Exact system-prompt section names this preset's Agents may carry. */
  keepSections: string[]
  /** Checkout root for preparation and legacy config compatibility; empty resolves from this module. */
  repoRoot: string
  /** Injected message source kinds that a RA2YR turn drops instead of reading. */
  dropSources: string[]
  /** Tools the host preset may not call; picking a wrong spawner is the real risk. */
  denyInHost: string[]
}

/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
  presetId: z.string().default('ra2yr'),
  hostPresetId: z.string().default('ra2yr-host'),
  toolPrefix: z.string().default('mcp__ra2yr__'),
  keepSections: z.array(String).default([...DEFAULT_KEPT_SECTIONS]),
  repoRoot: z.string().default(''),
  dropSources: z.array(String).default(['plugin:dsh-codegraph']),
  denyInHost: z.array(String).default(['spawn_teammate']),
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

/** Endpoint reporting one Agent's mode, for the button inside its session. */
const MODE_STATE_METHOD = 'ra2yr-mode/state'

/** Endpoint granting or lifting review mode for one Agent. */
const MODE_GRANT_METHOD = 'ra2yr-mode/grant'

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
  ctx.sessionProjections.register(modeProjectionDefinition)
  const composed = (agent: Agent): string | undefined =>
    (ctx.get('agentPresets') as AgentPresetLookup | undefined)?.composedPreset(agent.ctx)

  const policy = new SurfacePolicy<Agent>({
    composedPreset: composed,
    inheritedToolNames: agent => {
      const scope = scopeOf(agent.ctx)
      if (scope === undefined) throw new Error('RA2YR 工具限制需要 Agent 工具作用域。')
      return ctx.tools.schemas(scopeParentOf(scope)).map(tool => tool.name)
    },
    liveAgents: () => ctx.agents.list(),
  }, {
    presetIds: [config.presetId, config.hostPresetId].filter(id => id !== ''),
    toolPrefix: config.toolPrefix,
  })

  const learningPolicy = ctx.sandboxPolicy instanceof LearningSandboxPolicy ? ctx.sandboxPolicy : undefined
  learningPolicy?.setPresetIds([config.presetId, config.hostPresetId])
  const isRoom = (agent: Agent): boolean => [config.presetId, config.hostPresetId].includes(composed(agent) ?? '')
  const appliedReview = (agent: Agent): boolean => modeState(ctx, agent.session).applied === 'review'
  const reconcileMask = (agent: Agent, mode?: Mode): void => {
    if (isRoom(agent)) {
      if ((mode ?? modeState(ctx, agent.session).applied) === 'review') policy.release(agent)
      else policy.restore(agent)
    }
    policy.reconcile(agent)
  }
  const reconcileMasks = (): void => { for (const agent of ctx.agents.list()) reconcileMask(agent) }
  ctx.tools.guard(exec => {
    const agent = exec.agent as Agent | undefined
    if (agent === undefined || !isRoom(agent)) return undefined
    const denial = modeToolDenial(exec.name, exec.arguments, appliedReview(agent), config.toolPrefix)
    if (denial !== undefined) return denial
    if (exec.name === 'spawn_player' && composed(agent) !== config.hostPresetId) return '仅主持可派生玩家。'
    if (['read', 'read_image', 'glob', 'grep', 'write', 'edit', 'bash', 'skill'].includes(exec.name)) {
      const workspace = learningWorkspace()
      if (workspace.error !== undefined) return workspace.error
      if (learningPolicy === undefined) return '学习沙箱 policy 未挂载；不能仅凭 cwd 宣称写入隔离。'
      if (['write', 'edit'].includes(exec.name)
          && (ctx.get('fs') as { sandboxMode?: unknown } | undefined)?.sandboxMode === undefined) {
        return '文件 sandbox enforcement 不可用；拒绝学习写入。'
      }
      if (exec.name === 'bash'
          && (ctx.get('shell') as { sandboxMode?: unknown } | undefined)?.sandboxMode === undefined) {
        return 'bash sandbox enforcement 不可用；拒绝执行命令。'
      }
    }
    return undefined
  })

  // Run before agent-instructions.ensure so first-turn baseline is learning's.
  ctx.on('agent/pre-step', async (payload, next) => {
    const agent = payload.agent
    let notice: ReturnType<typeof modeNotice> | undefined
    if (isRoom(agent)) {
      const state = modeState(ctx, agent.session)
      // The host has one mode: any stale review record (for example from a
      // pre-change build) is corrected here instead of granting editing tools.
      const desired: Mode = composed(agent) === config.hostPresetId ? 'battle' : state.selected
      reconcileMask(agent, desired)
      if (state.applied !== desired) {
        recordAppliedMode(agent.session, desired)
        // The mode is now at the request boundary: it must be durable before the
        // model sees either the new tools or the new mode statement.
        if (!await ctx.sessions.flush(agent.session)) {
          throw new Error('模式缺少持久化 writer；拒绝继续模型请求。')
        }
        notice = modeNotice(desired === 'review')
      }
      const workspace = learningWorkspace()
      if (workspace.root !== undefined && ctx.workingDirectory.get(agent.session) !== workspace.root) {
        await ctx.workingDirectory.set(agent, workspace.root)
      }
    } else reconcileMask(agent)
    const decision = await next()
    return notice !== undefined && decision.kind === 'enter'
      ? { ...decision, messages: [...decision.messages, notice] } : decision
  }, { prepend: true })

  // Agent-scoped tools (the Team plugin registers them per Agent) are out of
  // reach of the mask, so the host's forbidden calls are refused at dispatch:
  // a teammate would inherit the host preset instead of composing the battle one.
  const denyInHost = new Set(config.denyInHost.filter(name => name !== ''))
  ctx.on('tools/pre-execute', async (exec, next) => {
    const agent = exec.agent as Agent | undefined
    if (agent !== undefined && denyInHost.has(exec.name)
        && composed(agent) === config.hostPresetId) {
      return { kind: 'deny', reason: `主持会话不使用 ${exec.name}；派生玩家请用 spawn_player。` }
    }
    return next()
  })

  const sourceKind = (message: unknown): string | undefined =>
    (message as { source?: { kind?: unknown } } | undefined)?.source?.kind as string | undefined
  const dropped = new Set([
    ...config.dropSources.filter(kind => kind !== ''),
    // Only relevant mid-turn: the step-1 case above ends the turn instead.
    'subagent-settled',
  ])

  // Two kinds of message are noise inside a game room: another plugin's
  // automatic context (CodeGraph front-loads a structural excerpt into every
  // user prompt) and a player's per-turn settlement notice. Both are removed
  // the moment they enter the inbox, so they never claim a turn, never wake an
  // idle host and never interrupt a running one. Filtering at the step instead
  // would have to reject the step (`blocked` ends the turn) or enter it empty.
  const roomOf = (preset: string | undefined): boolean =>
    preset !== undefined && (preset === config.presetId || preset === config.hostPresetId)

  ctx.on('agent/inbox/inserted', ({ agent, message }): void => {
    if (!roomOf(composed(agent))) return
    const kind = sourceKind(message)
    if (kind === undefined || !dropped.has(kind)) return
    if (agent.inbox.remove(message.id)) {
      ctx.logger.info(
        `dsh-ra2yr-agent: dropped an injected ${kind} message before it entered a turn`)
    }
  })

  // Backstop for a message that a driver already claimed before the removal ran.
  ctx.on('agent/pre-step', async (payload, next) => {
    if (!roomOf(composed(payload.agent))) return next()
    const decision = await next()
    if (decision.kind !== 'enter' || dropped.size === 0) return decision
    const kept = decision.messages.filter(message => {
      const kind = sourceKind(message)
      return kind === undefined || !dropped.has(kind)
    })
    if (kept.length === decision.messages.length) return decision
    ctx.logger.info(
      `dsh-ra2yr-agent: dropped ${String(decision.messages.length - kept.length)} injected message(s)`)
    // Never reject: a rejected step discards claimed work and ends the turn.
    return { ...decision, messages: kept }
  })

  // A host session that is closed or deleted must not keep the role: the MCP
  // process outlives it, and every later host session would be refused.
  ctx.on('agent/disposed', ({ agent }) => {
    const connection = ctx.get('ra2yrConnection') as
      { releaseHost?: (sessionId: string) => void } | undefined
    connection?.releaseHost?.(String(agent.session.id))
  })

  ctx.on('agent/created', ({ agent }): undefined => {
    reconcileMask(agent)
    return undefined
  })
  ctx.on('agent-preset/selected', (): undefined => {
    reconcileMasks()
    return undefined
  })
  ctx.on('tools/change', (): undefined => {
    reconcileMasks()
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
    if (agent === undefined) return next()
    const preset = composed(agent)
    if (preset !== config.presetId && preset !== config.hostPresetId) return next()
    // Review mode is an ordinary editing session with the game tools removed,
    // so it keeps the sections the mounted tool plugins registered.
    if (appliedReview(agent)) return next()
    const upstream = await next()
    return { ...upstream, sections: selectSections(upstream.sections, config.keepSections) }
  })

  // The settings page reads through DSH's authenticated /api bridge: a route
  // here inherits the browser session auth the carrier already enforces, so the
  // page needs no separate credential and no Remote code generation.
  ctx.inject(['connection'], (scoped) => {
    for (const method of [STATUS_METHOD, SAVE_METHOD, PREPARE_METHOD, PREPARE_STATUS_METHOD,
      ...MAP_METHODS]) {
      scoped.effect(() => scoped.connection.fetch.register({
        path: `${CONFIG_CHANNEL}/${method.slice('ra2yr-config/'.length)}`,
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: (request) => configResponse(request, config.repoRoot, method),
      }), `ra2yr-agent: config ${method} route`)
    }
  })

  registerModeContext(ctx, appliedReview, isRoom,
    agent => ctx.workingDirectory.get(agent.session))

  // Observe through the native read-only Session path, including cold children.
  // Neither this route nor selection creates/adopts an Agent.
  const observeMode = async (id: SessionId, signal: AbortSignal) => {
    using observation = await ctx.sessionQuery.observeSession(id, { signal })
    const values = observation.projections?.values
    const projection = values?.ra2yrMode as ModeProjection | undefined
    if (projection === undefined) throw new Error('会话模式 projection 不可用。')
    return { projection, preset: values?.agentPreset }
  }
  const handleMode = async (method: string, payload: unknown, signal: AbortSignal): Promise<Record<string, unknown>> => {
    const draft = payload as { sessionId?: unknown, review?: unknown } | null
    if (typeof draft?.sessionId !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,127}$/.test(draft.sessionId)
        || (method === MODE_GRANT_METHOD && typeof draft.review !== 'boolean')) {
      return { ok: false, error: { code: 'gateway/bad-request', message: '合法 sessionId 与 review 必填', details: {} } }
    }
    const id = draft.sessionId as SessionId
    const before = await observeMode(id, signal)
    if (![config.presetId, config.hostPresetId].includes(String(before.preset))) {
      return { ok: false, error: { code: 'ra2yr-mode/preset', message: '该会话不是 RA2YR 玩家或主持预设。', details: {} } }
    }
    if (method === MODE_STATE_METHOD) {
      return { ok: true, value: { ...before.projection, review: before.projection.selected === 'review' } }
    }
    // Review edits the learning checkout; the host only manages matches.
    if (String(before.preset) === config.hostPresetId && draft.review === true) {
      return { ok: false, error: { code: 'ra2yr-mode/role', message: '主持会话不提供复盘模式。', details: {} } }
    }
    try {
      const result = await selectMode(ctx, id, draft.review ? 'review' : 'battle', signal)
      const after = await observeMode(id, signal)
      return { ok: true, value: { ...after.projection, ...result, sessionId: id } }
    } catch (error) {
      if (error instanceof Error && error.name === 'SessionAlreadyOwnedError') {
        return { ok: false, error: { code: 'ra2yr-mode/conflict', message: '会话正在恢复或被其他 writer 持有，请重试。', details: {} } }
      }
      throw error
    }
  }

  ctx.inject(['connection'], (scoped) => {
    for (const method of [MODE_STATE_METHOD, MODE_GRANT_METHOD]) {
      scoped.effect(() => scoped.connection.fetch.register({
        path: `/api/${method}`,
        methods: ['POST'],
        requestBody: 'buffered',
        fetch: (request) => withEnvelope(request, method, payload => handleMode(method, payload, request.signal)),
      }), `ra2yr-agent: ${method} route`)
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
  return withEnvelope(request, method, (payload) => {
    const repository = repoRoot === '' ? defaultRepoRoot() : repoRoot
    const resolved = resolveConfigPath(repository)
    if (method === STATUS_METHOD) {
      return { ok: true, value: readStatus(resolved.path, resolved.origin) }
    }
    if (MAP_METHODS.includes(method)) {
      return mapReply(method, payload, readStatus(resolved.path, resolved.origin).content)
    }
    if (method === PREPARE_STATUS_METHOD) {
      return { ok: true, value: runner.snapshot() }
    }
    if (method === PREPARE_METHOD) {
      return prepareReply(resolved.path, repoRoot === '' ? defaultRepoRoot() : repoRoot)
    }
    return saveReply(resolved.path, payload, repository)
  })
}

/** How every route answers: one authenticated POST carrying a client envelope. */
type EnvelopeHandler = (payload: unknown) => Record<string, unknown> | Promise<Record<string, unknown>>

/**
 * Validate the Connection envelope and turn a handler result into a response.
 * @param request - the authenticated POST the carrier already admitted.
 * @param method - endpoint this route owns; a mismatched method is rejected.
 * @param handle - builds the RPC result for one payload.
 * @returns the envelope response, or a bare 4xx for a malformed call.
 */
async function withEnvelope(
  request: Request,
  method: string,
  handle: EnvelopeHandler,
): Promise<Response> {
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
  try {
    return reply(envelope.rpcId, await handle(envelope.payload))
  } catch (error: unknown) {
    if (error instanceof ConfigLocationError) {
      return reply(envelope.rpcId, {
        ok: false,
        error: { code: 'game-runtime/config-location', message: error.message, details: {} },
      })
    }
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

export type { PrepareSections } from './prepare-scope.ts'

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
function saveReply(configPath: string, payload: unknown, repoRoot: string): Record<string, unknown> {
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
  const saved = saveConfig(configPath, baseRevision, content as Record<string, unknown>, repoRoot)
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
/**
 * Whether a scoped update can rewrite the generated files of every seat.
 * @param content - the configuration being prepared.
 * @returns false when a record predates one of those files, forcing a full pass.
 */
function scopedUpdateCovers(content: Record<string, unknown>): boolean {
  const directories = targetDirectories(content)
  if (directories.length === 0) return false
  for (const directory of directories) {
    try {
      const record: unknown = JSON.parse(readFileSync(join(directory, MANIFEST_NAME), 'utf8'))
      const files = (record as { files?: unknown } | null)?.files
      if (!Array.isArray(files)) return false
      const names = files.map(entry => (entry as { file?: unknown } | null)?.file)
      for (const required of ['spawn.ini', 'ra2yrcpp.json', 'instance.json']) {
        if (!names.includes(required)) return false
      }
    } catch {
      return false
    }
  }
  return true
}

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
  const script = join(repoRoot, 'scripts', 'prepare_game.py')
  const sections = prepareSections(script, status.content)
  const fingerprint = prepareFingerprint(sections)
  // Each prepared directory records what its run consumed, so a seat prepared
  // from another configuration is never mistaken for a current one.
  const states = status.instances.map(instance => instance.manifest?.prepare ?? null)
  const prepared = states.length > 0
    && states.every(state => state !== null && state.fingerprint === fingerprint)
  // Re-running prepare rewrites a multi-gigabyte directory for nothing when the
  // deployed files still match the record and every seat consumed these inputs.
  if (mode === 'update' && prepared && status.ready.startReady) {
    return { ok: true, value: { accepted: false, skipped: true, mode, fingerprint } }
  }
  // Only the spawn block moved: rewriting spawn.ini alone skips the verification
  // and the copy pass over the whole prepared directory.
  const scope = mode === 'update' ? prepareScope(commonSections(states), sections) : 'full'
  // A spawn-only change must rewrite every generated runtime file, or the
  // record, the spawn configuration and the service port drift apart. It can
  // only be scoped when each record already lists those files.
  const only = scope === 'spawn' && scopedUpdateCovers(status.content)
    ? ['--only', 'spawn.ini,ra2yrcpp.json,instance.json']
    : []
  const python = process.env.RA2YR_PYTHON ?? 'python3'
  const plan: PreparePlan = {
    command: [python, script, '--config', configPath,
      ...(mode === 'update' ? ['--update', ...only] : []),
      '--prepare-state', JSON.stringify({ fingerprint, sections })],
    cwd: repoRoot,
    timeoutMs: PREPARE_TIMEOUT_MS,
    stages: prepareStageOrder(mode, scope),
  }
  const accepted = runner.start(plan)
  return { ok: true, value: { accepted, skipped: false, mode, scope, only, fingerprint,
    job: runner.snapshot() } }
}
