/**
 * Host-side RPC for the RA2YR match panel.
 *
 * The settings surface reads and writes the game configuration; this surface
 * drives the match lifecycle. It does not keep a second model of a match: the
 * MCP server owns registrations, processes and keys, and every read here is a
 * projection of `list_matches`/`get_seat_keys`. Mutations run as one background
 * job so a start that waits for every game port never blocks the browser
 * request, and a status poll never queues behind that start on the server's
 * lifecycle lane.
 *
 * @module dsh-ra2yr-agent/match-surface
 */

import type {
  MatchConfigView, MatchJobView, MatchKeysView, MatchProcessState, MatchSeatView, MatchView,
} from './match-view.ts'

// The panel's browser half imports the same vocabulary from `./match-view.ts`;
// re-exporting keeps the host surface unchanged for its existing consumers.
export type {
  MatchConfigView, MatchJobView, MatchKeysView, MatchPanelStatus, MatchProcessState,
  MatchSeatKeyView, MatchSeatView, MatchView,
} from './match-view.ts'

/** RPC channel this surface owns. */
export const MATCH_CHANNEL = '/api/ra2yr-match'

/** Every endpoint this surface owns. */
export const MATCH_METHODS = [
  'ra2yr-match/status',
  'ra2yr-match/register',
  'ra2yr-match/start',
  'ra2yr-match/stop',
  'ra2yr-match/reset',
  'ra2yr-match/keys',
] as const

/** Endpoint name carried in the client envelope. */
export type MatchMethod = (typeof MATCH_METHODS)[number]

/** One item of an MCP CallToolResult's content array. */
interface MatchContentItem {
  type?: unknown
  text?: unknown
}

/**
 * Minimal MCP call result this surface reads.
 *
 * Structural, not the SDK type, so the production connection and a test double
 * are both accepted without importing the client package here.
 */
export interface MatchToolResult {
  content?: readonly MatchContentItem[]
  structuredContent?: unknown
  isError?: boolean
}

/** The only connection capability this surface needs. */
export interface MatchConnection {
  callAs(caller: string, name: string, args: unknown): Promise<MatchToolResult>
}

/** What one job reports when its MCP call returns. */
export interface MatchJobOutcome {
  message: string
  /** The call returned, but the reported outcome was not a success. */
  failed?: boolean
}

/** Everything a route handler needs; built once per plugin apply. */
export interface MatchRouteOptions {
  connection: () => MatchConnection | undefined
  jobs: MatchJobRunner
  /** Reads the saved configuration summary; supplied by the host entry. */
  config: () => MatchConfigSnapshot
}

/** A missing or unreadable game configuration. */
export class MatchNoConfigError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'MatchNoConfigError'
  }
}

/** One lifecycle action is already running. */
export class MatchBusyError extends Error {
  constructor(kind: MatchJobView['kind']) {
    super(`已有对局操作正在进行（${kindLabel(kind)}），请等待其完成后再试。`)
    this.name = 'MatchBusyError'
  }
}

/** The MCP tool call itself failed, or returned something unusable. */
export class MatchToolError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'MatchToolError'
  }
}

/** The payload did not name a match (or carried a bad `force`). */
export class MatchBadRequestError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'MatchBadRequestError'
  }
}

/**
 * Run at most one lifecycle action, and remember the last status snapshot.
 *
 * A status poll while a job runs returns the remembered matches instead of
 * calling `list_matches`: the MCP server serializes lifecycle calls, so polling
 * during a start would wait for that start and could not report its progress.
 */
export class MatchJobRunner {
  private current: MatchJobView | null = null
  private matches: MatchView[] = []
  private disposed = false

  /** The latest job, copied so callers cannot mutate the running one. */
  snapshot(): MatchJobView | null {
    return this.current === null ? null : { ...this.current }
  }

  /** Whether an action owns the lifecycle lane right now. */
  busy(): boolean {
    return this.current?.state === 'running'
  }

  /** Refuse a second action without touching the MCP server. */
  assertIdle(): void {
    if (this.current?.state === 'running') throw new MatchBusyError(this.current.kind)
  }

  /** Last successfully shaped `list_matches`, used while a job is running. */
  cachedMatches(): MatchView[] {
    return this.matches.map(match => ({ ...match, seats: match.seats.map(seat => ({ ...seat })) }))
  }

  /** Replace the remembered matches after a successful status read. */
  remember(matches: MatchView[]): void {
    this.matches = matches
  }

  /**
   * Start one job in the background.
   * @param kind - action the panel asked for.
   * @param task - performs the MCP call and returns its readable outcome.
   * @returns the running job, before the task's result is known.
   * @throws MatchBusyError when another action is still running.
   */
  start(kind: MatchJobView['kind'], task: () => Promise<MatchJobOutcome>): MatchJobView {
    this.assertIdle()
    const job: MatchJobView = {
      kind,
      state: 'running',
      message: startingMessage(kind),
      startedAt: Date.now(),
    }
    this.current = job
    void this.run(job, task)
    return { ...job }
  }

  /** Drop the job and cached matches when the plugin is unloaded. */
  dispose(): void {
    this.disposed = true
    this.current = null
    this.matches = []
  }

  private async run(job: MatchJobView, task: () => Promise<MatchJobOutcome>): Promise<void> {
    try {
      const outcome = await task()
      if (this.disposed) return
      job.state = outcome.failed === true ? 'failed' : 'done'
      job.message = outcome.message
      job.finishedAt = Date.now()
    } catch (error: unknown) {
      if (this.disposed) return
      job.state = 'failed'
      job.message = `对局操作失败：${errorText(error)}`
      job.finishedAt = Date.now()
    }
  }
}

/** One config read plus the parsed content the action guard needs. */
export interface MatchConfigSnapshot {
  view: MatchConfigView
  content: Record<string, unknown> | null
  /** Why the path could not be resolved or the file could not be parsed. */
  error: string | null
}

/**
 * Shape the configuration summary from parsed file content.
 * @param path - resolved config path.
 * @param exists - whether the file exists on disk.
 * @param content - parsed document, or null when missing/unreadable.
 * @param parseError - why the file could not be read, or null when it parsed.
 * @returns the panel's config row.
 */
export function configView(
  path: string,
  exists: boolean,
  content: Record<string, unknown> | null,
  parseError: string | null = null,
): MatchConfigView {
  return {
    path, exists, map: mapName(content), players: playerCount(content), parseError,
  }
}

/**
 * Project a `list_matches` result into panel rows.
 * @param value - parsed MCP output with a `matches` array.
 * @returns one view per registered match.
 * @throws MatchToolError when the output is not the expected object.
 */
export function shapeMatches(value: unknown): MatchView[] {
  const record = asRecord(value)
  const raw = record?.matches
  if (!Array.isArray(raw)) throw new MatchToolError('MCP 返回的对局列表格式不正确（缺少 matches 数组）。')
  return raw.map((entry, index) => shapeMatch(entry, index))
}

/**
 * Project one match record from `list_matches`.
 * @param value - one element of the MCP `matches` array.
 * @param position - fallback id when the record has no `match` field.
 * @returns the match, its aggregate state and its seats.
 */
export function shapeMatch(value: unknown, position = 0): MatchView {
  const record = asRecord(value) ?? {}
  const rawSeats = record.seats
  const seats = Array.isArray(rawSeats)
    ? rawSeats.map((seat, index) => shapeSeat(seat, index))
    : []
  const state = aggregateState(record.state, seats.length)
  return {
    id: stringOr(record.match, `match-${String(position + 1)}`),
    name: stringOr(record.name, ''),
    state,
    running: record.running === true,
    seats,
  }
}

/**
 * Project one seat record from `list_matches`.
 * @param value - one seat record (`seat`, `name`, `port`, `process`, binding fields).
 * @param position - fallback index when the record has no `seat` number.
 * @returns the seat view, with its process state and message.
 */
export function shapeSeat(value: unknown, position = 0): MatchSeatView {
  const record = asRecord(value) ?? {}
  const process = asRecord(record.process)
  const game = asRecord(process?.game)
  const message = optionalString(process?.message) ?? optionalString(record.message)
  const rawState = mapProcessState(process?.state ?? record.state)
  const engineReady = game?.engine_ready === true
  // A launched process whose service port never answered is still starting:
  // handing out its key would tell a player to connect to a port that is down.
  const state = rawState === 'running' && !engineReady ? 'starting' : rawState
  return {
    index: integerOr(record.seat, position),
    name: stringOr(record.name, ''),
    port: integerOr(record.port, 0),
    bound: record.bound === true,
    holder: typeof record.holder === 'string' ? record.holder : null,
    state,
    engineReady,
    ...(message === undefined ? {} : { message }),
  }
}

/**
 * Project a `get_seat_keys` result.
 * @param value - parsed MCP output with a `seats` array.
 * @param requested - match asked for, used when the tool omits its id.
 * @returns the match id and each seat's key when the tool still has one.
 */
export function shapeSeatKeys(value: unknown, requested: string): MatchKeysView {
  const record = asRecord(value) ?? {}
  const raw = record.seats
  const seats = Array.isArray(raw)
    ? raw.map((entry, position) => {
      const seat = asRecord(entry) ?? {}
      const key = optionalString(seat.key)
      return {
        index: integerOr(seat.seat_index, integerOr(seat.seat, position)),
        name: stringOr(seat.name, ''),
        ...(key === undefined ? {} : { key }),
      }
    })
    : []
  const reported = stringOr(record.match_id, '') || stringOr(record.match, '')
  return { match: reported === '' ? requested : reported, seats }
}

/** Map one process/aggregate state string into the panel vocabulary. */
export function mapProcessState(value: unknown): MatchProcessState {
  if (typeof value !== 'string') return 'unknown'
  switch (value.toLowerCase()) {
    case 'starting': return 'starting'
    case 'running': return 'running'
    case 'stopped': return 'stopped'
    case 'error':
    case 'failed': return 'error'
    default: return 'unknown'
  }
}

/**
 * Parse one MCP CallToolResult.
 * @param result - the tool result.
 * @returns `structuredContent` first, else the JSON text content.
 * @throws MatchToolError with the server's text when `isError` is true.
 */
export function readToolValue(result: MatchToolResult): unknown {
  if (result.isError === true) throw new MatchToolError(toolErrorText(result))
  if (result.structuredContent !== undefined && result.structuredContent !== null) {
    return result.structuredContent
  }
  const text = toolText(result)
  if (text === undefined || text.trim() === '') {
    throw new MatchToolError('MCP 工具没有返回内容。')
  }
  try {
    return JSON.parse(text) as unknown
  } catch {
    throw new MatchToolError(`MCP 工具返回了无法解析的内容：${text.slice(0, 200)}`)
  }
}

/**
 * Answer one authenticated POST on the match channel.
 * @param request - the carrier-admitted request.
 * @param method - endpoint this route owns.
 * @param options - connection lookup and the shared job runner.
 * @returns the Connection envelope, or a bare 4xx for a malformed call.
 */
export async function matchResponse(
  request: Request,
  method: string,
  options: MatchRouteOptions,
): Promise<Response> {
  return withEnvelope(request, method, payload => handleMatch(method, payload, options))
}

/** How every route answers: one authenticated POST carrying a client envelope. */
type MatchHandler = (payload: unknown) => Record<string, unknown> | Promise<Record<string, unknown>>

/** One RPC reply in the Connection envelope; failures stay JSON too. */
function reply(rpcId: string, result: unknown): Response {
  return new Response(JSON.stringify({ type: 'server-response', rpcId, result }), {
    headers: { 'content-type': 'application/json' },
  })
}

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
  handle: MatchHandler,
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
    return reply(envelope.rpcId, { ok: false, error: failure(error) })
  }
}

/** One RPC failure, with the stable code the panel switches on. */
function failure(error: unknown): { code: string, message: string } {
  if (error instanceof MatchNoConfigError) return { code: 'no_config', message: error.message }
  if (error instanceof MatchBusyError) return { code: 'busy', message: error.message }
  if (error instanceof MatchBadRequestError) return { code: 'bad_request', message: error.message }
  if (error instanceof MatchToolError) return { code: 'tool_failed', message: error.message }
  return { code: 'internal', message: errorText(error) }
}

/** Dispatch one validated envelope after the route already matched. */
async function handleMatch(
  method: string,
  payload: unknown,
  options: MatchRouteOptions,
): Promise<Record<string, unknown>> {
  if (method === 'ra2yr-match/status') return statusReply(options)
  if (method === 'ra2yr-match/keys') return keysReply(options, payload)
  if (method === 'ra2yr-match/register') return registerReply(options)
  if (method === 'ra2yr-match/start') return startReply(options, payload)
  if (method === 'ra2yr-match/stop') return stopReply(options, payload)
  if (method === 'ra2yr-match/reset') return resetReply(options)
  throw new MatchToolError(`未知的对局接口：${method}`)
}

/** One panel snapshot; a running job suppresses the `list_matches` call. */
async function statusReply(options: MatchRouteOptions): Promise<Record<string, unknown>> {
  const config = options.config()
  const job = options.jobs.snapshot()
  if (job?.state === 'running') {
    return { ok: true, value: {
      config: config.view, matches: options.jobs.cachedMatches(), job, mcp: 'ready',
    } }
  }
  try {
    const matches = shapeMatches(await callTool(options, 'list_matches', {}))
    options.jobs.remember(matches)
    return { ok: true, value: { config: config.view, matches, job, mcp: 'ready' } }
  } catch (error: unknown) {
    // A crashed or restarting MCP child must not blank the section: the config
    // summary is a local file read, and the last match list is still the best
    // thing the panel can show until the child answers again.
    return { ok: true, value: {
      config: config.view,
      matches: options.jobs.cachedMatches(),
      job,
      mcp: 'unavailable',
      mcpError: errorText(error),
    } }
  }
}

/** Register the saved configuration; keys rotate only when the server says so. */
function registerReply(options: MatchRouteOptions): Record<string, unknown> {
  options.jobs.assertIdle()
  requireConfig(options)
  const job = options.jobs.start('register', async () => ({
    message: registerMessage(await callTool(options, 'register_match', {})),
  }))
  return { ok: true, value: { job } }
}

/** Start every seat of one match without waiting for the game ports in the request. */
function startReply(options: MatchRouteOptions, payload: unknown): Record<string, unknown> {
  options.jobs.assertIdle()
  const match = matchArgument(payload)
  requireConfig(options)
  const job = options.jobs.start('start', async () => startOutcome(
    await callTool(options, 'start_match', { match })))
  return { ok: true, value: { job } }
}

/** Stop every seat, with an optional forced kill; never blocked by a missing config. */
function stopReply(options: MatchRouteOptions, payload: unknown): Record<string, unknown> {
  options.jobs.assertIdle()
  const record = asRecord(payload)
  const match = matchArgument(payload)
  const force = record?.force
  if (force !== undefined && typeof force !== 'boolean') {
    throw new MatchBadRequestError('force 必须是布尔值。')
  }
  const args = force === true ? { match, force: true } : { match }
  const job = options.jobs.start('stop', async () => stopOutcome(
    await callTool(options, 'stop_match', args)))
  return { ok: true, value: { job } }
}

/** Drop every registration, then register the saved configuration from disk. */
function resetReply(options: MatchRouteOptions): Record<string, unknown> {
  options.jobs.assertIdle()
  requireConfig(options)
  const job = options.jobs.start('reset', async () => resetOutcome(options))
  return { ok: true, value: { job } }
}

/**
 * Stop all matches, then re-register from the saved configuration.
 *
 * A match that cannot confirm every seat stopped keeps the reset from
 * registering a second time: two live registrations over one directory set
 * would hand out keys to a game the panel no longer controls.
 * @param options - route dependencies.
 * @returns the job's readable outcome.
 */
async function resetOutcome(options: MatchRouteOptions): Promise<MatchJobOutcome> {
  const matches = shapeMatches(await callTool(options, 'list_matches', {}))
  const failures: string[] = []
  for (const match of matches) {
    try {
      const outcome = stopOutcome(await callTool(options, 'stop_match', { match: match.id }))
      if (outcome.failed === true) failures.push(outcome.message)
    } catch (error: unknown) {
      failures.push(`对局 ${match.name === '' ? match.id : match.name}：${errorText(error)}`)
    }
  }
  if (failures.length > 0) {
    const detail = failures.map(text => text.replace(/[。.]$/, '')).join('；')
    return { failed: true, message: `重置未完成，未创建新注册：${detail}。` }
  }
  const registered = await callTool(options, 'register_match', {})
  return {
    message: matches.length === 0
      ? registerMessage(registered)
      : `已重置 ${String(matches.length)} 场旧对局。${registerMessage(registered)}`,
  }
}

/** Read seat keys only when explicitly asked; `status` never includes them. */
async function keysReply(options: MatchRouteOptions, payload: unknown): Promise<Record<string, unknown>> {
  const match = matchArgument(payload)
  // Lifecycle tools share one worker on the MCP server: reading keys while a
  // start is queued would wait for that start and then time out.
  options.jobs.assertIdle()
  const value = await callTool(options, 'get_seat_keys', { match })
  return { ok: true, value: shapeSeatKeys(value, match) }
}

/** Call one lifecycle tool as the panel's synthetic session. */
async function callTool(options: MatchRouteOptions, name: string, args: unknown): Promise<unknown> {
  const connection = options.connection()
  if (connection === undefined) {
    throw new MatchToolError('RA2YR MCP 连接尚未就绪；请稍后重试。')
  }
  return readToolValue(await connection.callAs('ra2yr-ui', name, args))
}

/** Refuse lifecycle actions until a readable configuration exists. */
function requireConfig(options: MatchRouteOptions): void {
  const config = options.config()
  if (config.content !== null) return
  if (config.error !== null && config.view.path === '') {
    throw new MatchNoConfigError(`无法解析游戏配置路径：${config.error}。`
      + '请检查 RA2YR_AGENT_HOME 或 RA2YR_GAME_CONFIG 后重试。')
  }
  if (config.error !== null && config.view.exists) {
    throw new MatchNoConfigError(`游戏配置无法读取（${config.view.path}）：${config.error}；`
      + '请在设置页重新保存后再试。')
  }
  throw new MatchNoConfigError(`未找到游戏配置 ${config.view.path}；`
    + '请先在设置页保存对局配置，再注册或启动对局。')
}

/** The `{match}` payload both start and stop require. */
function matchArgument(payload: unknown): string {
  const record = asRecord(payload)
  const match = record?.match
  if (typeof match !== 'string' || match === '') {
    throw new MatchBadRequestError('缺少对局标识：请提供非空的 match。')
  }
  return match
}

/** Readable completion message for a registration. */
function registerMessage(value: unknown): string {
  const record = asRecord(value)
  const seats = record?.seats
  const count = Array.isArray(seats) ? seats.length : 0
  if (record?.keys_rotated === true) {
    return `对局已注册（${String(count)} 个席位），席位钥匙已重新生成。`
  }
  if (record?.changed === true) return `对局配置已更新（${String(count)} 个席位）。`
  return `对局已注册（${String(count)} 个席位）。`
}

/** Completion outcome for a start: per-seat failures are still a failed job. */
function startOutcome(value: unknown): MatchJobOutcome {
  const record = asRecord(value)
  const raw = typeof record?.state === 'string' ? record.state : ''
  const state = stateLabel(raw)
  const failed = raw === 'partial' || raw === 'failed' || raw === 'error'
    || raw === 'stopped' || raw === 'empty'
  if (!failed) {
    const seats = Array.isArray(record?.seats) ? record.seats : []
    const notReady = seats.filter((entry) => {
      const seat = asRecord(entry)
      const process = asRecord(seat?.process)
      const game = asRecord(process?.game)
      return process?.state === 'running' && game?.engine_ready !== true
    }).length
    return {
      message: notReady === 0
        ? `对局已启动：${state}。`
        : `对局已启动：${state}，但 ${String(notReady)} 个席位端口尚未就绪，请稍后再让玩家连接。`,
    }
  }
  const detail = seatFailureDetail(value)
  return {
    message: `对局启动未完全成功：${state}。${detail === '' ? '' : ` ${detail}`}`.trim(),
    failed: true,
  }
}

/** Completion outcome for a stop; any seat that did not confirm stops the success. */
function stopOutcome(value: unknown): MatchJobOutcome {
  const record = asRecord(value)
  const seats = record?.seats
  const rows = Array.isArray(seats) ? seats : []
  // Only a confirmed stop counts. A live process reports state "running" with
  // stopped:false, and calling that success would hide a window that is still
  // holding the match.
  const survivors = rows.filter((entry) => {
    const seat = asRecord(entry)
    const state = typeof seat?.state === 'string' ? seat.state.toLowerCase() : ''
    return state !== 'stopped' || seat?.stopped === false
  })
  if (survivors.length === 0) {
    const forced = rows.filter(entry => asRecord(entry)?.forced === true).length
    return {
      message: forced === 0
        ? `对局已停止（${String(rows.length)} 个席位）。`
        : `对局已停止（${String(rows.length)} 个席位，其中 ${String(forced)} 个被强制终止）。`,
    }
  }
  const detail = survivors.map((entry) => {
    const seat = asRecord(entry)
    const index = integerOr(seat?.seat, -1)
    const message = optionalString(seat?.message) ?? '状态未确认'
    return index < 0 ? message : `席位 ${String(index + 1)}：${message}`
  }).join('；')
  return {
    message: `对局停止未完全成功：${detail}。`,
    failed: true,
  }
}

/** First readable per-seat failure, for the job message. */
function seatFailureDetail(value: unknown): string {
  const record = asRecord(value)
  const seats = record?.seats
  if (!Array.isArray(seats)) return ''
  for (const entry of seats) {
    const seat = asRecord(entry)
    if (seat === undefined) continue
    const process = asRecord(seat.process)
    const message = optionalString(seat.message) ?? optionalString(process?.message)
    if (message === undefined) continue
    const index = integerOr(seat.seat, -1)
    return index < 0 ? message : `席位 ${String(index + 1)}：${message}`
  }
  return ''
}

/** Human label for the MCP aggregate state. */
function stateLabel(state: string): string {
  switch (state.toLowerCase()) {
    case 'running': return '运行中'
    case 'starting': return '启动中'
    case 'stopped': return '已停止'
    case 'partial': return '部分席位异常'
    case 'empty': return '没有席位'
    case 'error':
    case 'failed': return '启动失败'
    default: return state === '' ? '状态未知' : state
  }
}

/** Initial job message so a poll has something readable immediately. */
function startingMessage(kind: MatchJobView['kind']): string {
  switch (kind) {
    case 'register': return '正在注册对局…'
    case 'start': return '正在启动对局，等待所有席位就绪…'
    case 'stop': return '正在关闭对局…'
    case 'reset': return '正在重置对局并重新读取配置…'
  }
}

/** Chinese label used by the busy refusal. */
function kindLabel(kind: MatchJobView['kind']): string {
  switch (kind) {
    case 'register': return '注册对局'
    case 'start': return '启动对局'
    case 'stop': return '关闭对局'
    case 'reset': return '重置对局'
  }
}

/** Config summary `map` is the map file's name, never its host path. */
function mapName(content: Record<string, unknown> | null): string | null {
  const map = content?.map_file
  if (typeof map !== 'string' || map === '') return null
  // Works for both separators, so this module stays free of node:path and can
  // be type-checked by the browser half that imports its view types.
  const normalized = map.replace(/\\/g, '/').replace(/\/+$/, '')
  const name = normalized.slice(normalized.lastIndexOf('/') + 1)
  return name === '' ? map : name
}

/** Human seats the configuration declares, matching the Python `agent_count`. */
function playerCount(content: Record<string, unknown> | null): number {
  const spawn = asRecord(content?.spawn)
  const players = spawn?.players
  if (!Array.isArray(players)) return 0
  return players.filter(entry => {
    const type = asRecord(entry)?.type ?? 'computer'
    return type === 'agent'
  }).length
}

/** Aggregate the MCP handled, or derive one when the field is missing. */
function aggregateState(value: unknown, seatCount: number): MatchView['state'] {
  if (seatCount === 0) return 'empty'
  if (typeof value === 'string' && value.toLowerCase() === 'partial') return 'partial'
  return mapProcessState(value)
}

/** The server's text for a failed call, falling back to its structured body. */
function toolErrorText(result: MatchToolResult): string {
  const text = toolText(result)
  if (text !== undefined && text.trim() !== '') return text
  const structured = result.structuredContent
  if (typeof structured === 'string' && structured !== '') return structured
  if (structured !== undefined && structured !== null) {
    try {
      return JSON.stringify(structured)
    } catch {
      return 'MCP 工具调用失败。'
    }
  }
  return 'MCP 工具调用失败。'
}

/** Concatenate the text blocks of one tool result. */
function toolText(result: MatchToolResult): string | undefined {
  const content = result.content
  if (!Array.isArray(content)) return undefined
  const parts: string[] = []
  for (const item of content) {
    if (typeof item.text === 'string') parts.push(item.text)
  }
  return parts.length === 0 ? undefined : parts.join('\n')
}

/** One object-valued record, or undefined for anything else. */
function asRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : undefined
}

/** A string field, or the fallback. */
function stringOr(value: unknown, fallback: string): string {
  return typeof value === 'string' ? value : fallback
}

/** An optional non-empty string field. */
function optionalString(value: unknown): string | undefined {
  return typeof value === 'string' && value !== '' ? value : undefined
}

/** An integer field, or the fallback. */
function integerOr(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isInteger(value) ? value : fallback
}

/** Readable text for an unexpected throw. */
function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}
