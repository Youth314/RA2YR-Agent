/**
 * Model-facing `game_python` adapter over the MCP run control tools.
 *
 * The MCP server exposes a script as a run handle (`game_python_start` /
 * `game_python_read` / `game_python_cancel` / `game_python_current`); the DSH
 * job registry owns the background job id, output ring, waiting, killing,
 * completion notices and the `job_*` tools. This row connects the two: it
 * starts a run, registers a `game_python` job whose producer polls chunks into
 * that job, and gives the model the same `mcp__<server>__game_python` name the
 * direct MCP tool used to carry.
 *
 * @module dsh-ra2yr-agent/game-python
 */

import { randomUUID } from 'node:crypto'
import type { Context } from '@deepseek-ai/cordis'
import { HarnessError } from '@deepseek-ai/dsh-llm'
import { TOOL_ABORTED, defineTool } from '@deepseek-ai/dsh-tools'
import type {
  JobAppendOptions,
  JobChunk,
  JobHandle,
  JobHooks,
  JobId,
  JobOutcome,
  JobRegistry,
  JobView,
} from '@deepseek-ai/dsh-jobs'
import type { JsonValue } from '@deepseek-ai/dsh-util-values'
import type { CallToolResult } from '@modelcontextprotocol/client'
import z from '@deepseek-ai/schemastery'
import type { Ra2yrConnection } from './connection.ts'
import { publicName } from './tools.ts'

declare module '@deepseek-ai/dsh-jobs' {
  interface JobKindMap {
    game_python: 'game_python'
  }
}

/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-game-python'

/** The preset publishes this row only after the shared connection and tools exist. */
export const inject = ['tools', 'ra2yrConnection']

/** Default MCP namespace, matching the preset's `ra2yr-tools` row. */
const DEFAULT_SERVER_NAME = 'ra2yr'

/** Foreground wait budget default and bounds, in seconds. */
const DEFAULT_TIMEOUT_S = 120
const MIN_TIMEOUT_S = 1
const MAX_TIMEOUT_S = 600

/** Polling cadence and bounded retry policy for connection failures. */
const POLL_INTERVAL_MS = 250
const READ_ATTEMPTS = 5
const READ_MAX_DELAY_MS = 1000

/** After a kill, wait this long for the run to settle before reporting killed. */
const CANCEL_SETTLE_MS = 5000

/** Per-read model-facing output cap, matching the MCP read ceiling. */
const OUTPUT_LIMIT_BYTES = 262144

/** Maximum job label length. */
const LABEL_LIMIT = 120

/** Resolved adapter config. */
export interface Config {
  /** MCP tool namespace used in the public tool name (default `ra2yr`). */
  serverName?: string
}

/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
  serverName: z.string().default(DEFAULT_SERVER_NAME),
}) as unknown as z<Partial<Config>, Config>

/** One terminal outcome's result payload carried by `JobOutcome.result`. */
interface TerminalPayload {
  status: string
  exception: JsonValue
  workspace: string
  reset: boolean
  last_call_may_have_submitted: boolean
}

/** The subset of a terminal read used to reconstruct a missing result. */
interface TerminalFallback {
  status: string
  exception: JsonValue
  workspace: string
  reset: boolean
}

/** One valid chunk returned by `game_python_read`. */
type RunChunk = { stream: 'stdout' | 'stderr'; text: string }

/** Validated `game_python_read` response. */
interface RunRead {
  chunks: RunChunk[]
  nextCursor: number
  eof: boolean
  status: string
  exception: JsonValue
  lost: boolean
  workspace: string | undefined
  reset: boolean | undefined
}

/** Validated `game_python_start` response. */
interface StartInfo {
  runId: string
  workspace: string
  reset: boolean
}

/** One live polling producer the plugin teardown can stop. */
interface ActiveRun {
  dispose(): void
}

/** Inputs one producer needs beyond the DSH job handle. */
interface RunInput {
  connection: Ra2yrConnection
  sessionId: string
  runId: string
  workspace: string
  reset: boolean
  active: Set<ActiveRun>
}

/** Foreground result returned to the model. */
interface ForegroundResult {
  kind: 'foreground'
  status: string
  stdout: string
  stderr: string
  exception: JsonValue
  last_call_may_have_submitted: boolean
  workspace: string
  reset: boolean
}

/** Union of the tool's three output shapes. */
type GamePythonResult =
  | { kind: 'background'; jobId: string; label: string }
  | { kind: 'promoted'; jobId: string; timeoutMs: number; output: string }
  | ForegroundResult

/** A control response (`isError`) rather than a run's own terminal status. */
class ControlError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ControlError'
  }
}

/** A terminal `game_python` run to abort scheduling to the job registry. */
function isTerminal(status: string): boolean {
  return status !== 'running' && status !== 'stopping'
}

/** One record or undefined for anything else. */
function asRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown>
    : undefined
}

/** Coerce a parsed value into lossless JSON. */
function jsonValue(value: unknown): JsonValue {
  if (value === undefined) return null
  if (value === null || typeof value === 'string' || typeof value === 'number'
      || typeof value === 'boolean') return value
  try {
    return JSON.parse(JSON.stringify(value)) as JsonValue
  } catch {
    return null
  }
}

/** Concatenate the text blocks of one MCP tool result. */
function resultText(result: CallToolResult): string | undefined {
  const content: unknown = result.content
  if (!Array.isArray(content)) return undefined
  const parts: string[] = []
  for (const item of content) {
    const block = asRecord(item)
    if (block?.type === 'text' && typeof block.text === 'string') parts.push(block.text)
  }
  return parts.length === 0 ? undefined : parts.join('\n')
}

/** The server's text for a failed control call, falling back to its structured body. */
function controlErrorText(result: CallToolResult): string {
  const text = resultText(result)
  if (text !== undefined && text.trim() !== '') return text
  const structured = result.structuredContent
  if (typeof structured === 'string' && structured !== '') return structured
  if (structured !== undefined && structured !== null) {
    try {
      return JSON.stringify(structured)
    } catch {
      return 'MCP tool call failed'
    }
  }
  return 'MCP tool call failed'
}

/**
 * Read one MCP control result: `structuredContent` first, else JSON text.
 * @param result - the control tool's call result.
 * @returns the structured value.
 * @throws ControlError when the server reported `isError`.
 */
function resultValue(result: CallToolResult): unknown {
  if (result.isError === true) throw new ControlError(controlErrorText(result))
  const structured = result.structuredContent
  if (structured !== undefined && structured !== null) return structured
  const text = resultText(result)
  if (text === undefined || text.trim() === '') throw new Error('MCP tool returned no content')
  try {
    return JSON.parse(text) as unknown
  } catch {
    throw new Error(`MCP tool returned non-JSON content: ${text.slice(0, 200)}`)
  }
}

/** Human-readable type/message for one exception value. */
function exceptionDetail(exception: JsonValue): string | undefined {
  const record = asRecord(exception)
  if (record === undefined) {
    return typeof exception === 'string' && exception.trim() !== '' ? exception : undefined
  }
  const type = typeof record.type === 'string' && record.type !== '' ? record.type : undefined
  const message = typeof record.message === 'string' && record.message !== '' ? record.message : undefined
  if (type !== undefined && message !== undefined) return `${type}: ${message}`
  return type ?? message
}

/** Render an exception, including a traceback when the server supplied one. */
function renderException(exception: JsonValue): string | undefined {
  const record = asRecord(exception)
  if (record === undefined) return exceptionDetail(exception)
  const detail = exceptionDetail(exception)
  const traceback = typeof record.traceback === 'string' && record.traceback.trim() !== ''
    ? record.traceback
    : undefined
  if (detail === undefined) return traceback
  return traceback === undefined ? detail : `${detail}\n${traceback}`
}

/** Whether the last RPC may already have been submitted before this terminal state. */
function lastCallMayHaveSubmitted(status: string, exception: JsonValue): boolean {
  if (status === 'timeout' || status === 'cancelled') return true
  if (status !== 'error') return false
  const type = asRecord(exception)?.type
  return typeof type === 'string'
    && ['Timeout', 'RpcTimeout', 'WorkerExited', 'ProtocolError'].includes(type)
}

/** Build the JSON result `job_output` and the foreground path read back. */
function runResultJson(
  status: string,
  exception: JsonValue,
  workspace: string,
  reset: boolean,
): string {
  return JSON.stringify({
    status,
    exception,
    workspace,
    reset,
    last_call_may_have_submitted: lastCallMayHaveSubmitted(status, exception),
  } satisfies TerminalPayload)
}

/** Map one terminal MCP run status onto the DSH job outcome vocabulary. */
function runOutcome(
  status: string,
  exception: JsonValue,
  workspace: string,
  reset: boolean,
  cancelReason: string | undefined,
): JobOutcome {
  const result = runResultJson(status, exception, workspace, reset)
  switch (status) {
    case 'ok':
      return { status: 'completed', detail: 'ok', result }
    case 'timeout':
      return { status: 'failed', detail: 'timeout: max runtime', result }
    case 'cancelled': {
      const reason = cancelReason !== undefined && cancelReason.trim() !== ''
        ? cancelReason.trim()
        : exceptionDetail(exception)
      return { status: 'killed', detail: reason === undefined ? 'cancelled' : `cancelled: ${reason}`, result }
    }
    case 'error':
      return { status: 'failed', detail: exceptionDetail(exception) ?? 'error', result }
    default:
      return { status: 'failed', detail: `unknown game_python status: ${status}`, result }
  }
}

/** Parse one `game_python_start` response. */
function parseStart(value: unknown): StartInfo {
  const record = asRecord(value)
  if (record === undefined) throw new Error('game_python_start returned no object')
  const runId = record.run_id
  if (typeof runId !== 'string' || runId === '') throw new Error('game_python_start returned no run_id')
  return {
    runId,
    workspace: typeof record.workspace === 'string' ? record.workspace : '',
    reset: record.reset === true,
  }
}

/** Parse and validate one `game_python_read` response. */
function parseRead(value: unknown): RunRead {
  const record = asRecord(value)
  if (record === undefined) throw new Error('game_python_read returned no object')
  if (!Array.isArray(record.chunks)) throw new Error('game_python_read returned no chunks array')
  const chunks: RunChunk[] = []
  for (const entry of record.chunks) {
    const chunk = asRecord(entry)
    if (chunk === undefined || typeof chunk.text !== 'string') {
      throw new Error('game_python_read returned a malformed chunk')
    }
    chunks.push({ stream: chunk.stream === 'stderr' ? 'stderr' : 'stdout', text: chunk.text })
  }
  const nextCursor = record.next_cursor
  if (typeof nextCursor !== 'number' || !Number.isInteger(nextCursor) || nextCursor < 0) {
    throw new Error('game_python_read returned an invalid next_cursor')
  }
  if (typeof record.eof !== 'boolean') throw new Error('game_python_read returned an invalid eof')
  if (typeof record.status !== 'string') throw new Error('game_python_read returned an invalid status')
  return {
    chunks,
    nextCursor,
    eof: record.eof,
    status: record.status,
    exception: jsonValue(record.exception),
    lost: record.lost === true,
    workspace: typeof record.workspace === 'string' ? record.workspace : undefined,
    reset: typeof record.reset === 'boolean' ? record.reset : undefined,
  }
}

/** Parse the terminal result JSON carried by the job, falling back to the projection. */
function parseTerminalPayload(raw: string | undefined, fallback: TerminalFallback): TerminalPayload {
  if (raw !== undefined) {
    try {
      const value = asRecord(JSON.parse(raw))
      if (value !== undefined) {
        const status = typeof value.status === 'string' ? value.status : fallback.status
        const exception = value.exception === undefined ? fallback.exception : jsonValue(value.exception)
        const workspace = typeof value.workspace === 'string' ? value.workspace : fallback.workspace
        const reset = typeof value.reset === 'boolean' ? value.reset : fallback.reset
        const last = typeof value.last_call_may_have_submitted === 'boolean'
          ? value.last_call_may_have_submitted
          : lastCallMayHaveSubmitted(status, exception)
        return {
          status,
          exception,
          workspace,
          reset,
          last_call_may_have_submitted: last,
        }
      }
    } catch {
      // A producer result that is not JSON falls back to the job projection.
    }
  }
  return {
    ...fallback,
    last_call_may_have_submitted: lastCallMayHaveSubmitted(fallback.status, fallback.exception),
  }
}

/** Map a settled job projection to the MCP status vocabulary when no result arrived. */
function fallbackTerminal(view: JobView, workspace: string, reset: boolean): TerminalFallback {
  const status = view.status === 'completed' ? 'ok' : view.status === 'killed' ? 'cancelled' : 'error'
  return { status, exception: null, workspace, reset }
}

/** Model-facing label: explicit description, else the file or the first non-empty code line. */
function gamePythonLabel(args: { code?: string; file?: string; description?: string }): string {
  const explicit = typeof args.description === 'string' ? args.description.trim() : ''
  if (explicit !== '') return [...explicit].slice(0, LABEL_LIMIT).join('')
  if (typeof args.file === 'string' && args.file.trim() !== '') {
    return [...args.file.trim()].slice(0, LABEL_LIMIT).join('')
  }
  if (typeof args.code === 'string') {
    const line = args.code.split(/\r?\n/).find(candidate => candidate.trim() !== '')
    if (line !== undefined) return [...line.trim()].slice(0, LABEL_LIMIT).join('')
  }
  return 'game_python'
}

/** Render job ring chunks the same way the stock job tools do. */
function renderChunks(
  chunks: readonly JobChunk[],
  lossy: boolean,
  spillPaths: readonly string[],
): string {
  const visible = chunks.filter(chunk => chunk.channel !== 'log')
  const out = visible.filter(chunk => chunk.channel !== 'stderr').map(chunk => chunk.text).join('')
  const err = visible.filter(chunk => chunk.channel === 'stderr').map(chunk => chunk.text).join('')
  const separator = out.length > 0 && !out.endsWith('\n') ? '\n' : ''
  const body = out + (err.length > 0 ? `${separator}[stderr]\n${err}` : '')
  if (!lossy && !visible.some(chunk => chunk.gapBefore === true)) return body
  const notice = `[some output was dropped from memory; full output: ${
    spillPaths.length > 0 ? spillPaths.join(', ') : '(unavailable)'}]`
  return `${body}${body.length > 0 && !body.endsWith('\n') ? '\n' : ''}${notice}`
}

/** Split one consuming read into the foreground result's stdout and stderr. */
function aggregateChunks(chunks: readonly JobChunk[]): { stdout: string; stderr: string } {
  let stdout = ''
  let stderr = ''
  for (const chunk of chunks) {
    if (chunk.channel === 'log') continue
    if (chunk.channel === 'stderr') stderr += chunk.text
    else stdout += chunk.text
  }
  return { stdout, stderr }
}

/** Render one tool value as model-facing text. */
function renderResult(value: GamePythonResult): string {
  switch (value.kind) {
    case 'background':
      return `started background job ${value.jobId} (${value.label}). `
        + 'Use job_output to read its output, job_kill to stop it, and job_list to list your jobs.'
    case 'promoted': {
      const head = value.output.length > 0
        ? `${value.output}${value.output.endsWith('\n') ? '' : '\n'}`
        : ''
      return `${head}foreground wait timed out after ${value.timeoutMs}ms; job ${value.jobId} `
        + 'continues in the background. Use job_output to read its output and job_kill to stop it.'
    }
    case 'foreground': {
      const parts: string[] = []
      if (value.stdout.length > 0) parts.push(value.stdout)
      if (value.stderr.length > 0) parts.push(`[stderr]\n${value.stderr}`)
      const exception = renderException(value.exception)
      if (exception !== undefined && exception !== '') parts.push(exception)
      parts.push(`[status: ${value.status}]`)
      return parts.join('\n')
    }
  }
}

/** A bounded, wakable sleep used between polls. */
function createSleeper(): { sleep(ms: number): Promise<void>; wake(): void } {
  let wakeCurrent: (() => void) | undefined
  return {
    sleep(ms: number): Promise<void> {
      return new Promise(resolve => {
        const done = (): void => {
          wakeCurrent = undefined
          resolve()
        }
        const timer = setTimeout(done, ms)
        wakeCurrent = () => {
          clearTimeout(timer)
          done()
        }
      })
    },
    wake(): void {
      wakeCurrent?.()
    },
  }
}

/** Trigger one best-effort remote cancel. */
function sendCancel(
  connection: Ra2yrConnection,
  sessionId: string,
  runId: string,
  reason: string | undefined,
): void {
  const args: Record<string, unknown> = { run_id: runId }
  if (reason !== undefined && reason !== '') args.reason = reason
  void connection.callAs(sessionId, 'game_python_cancel', args).catch(() => {})
}

/**
 * Register the producer hooks for one started run and begin polling it.
 *
 * Polling appends chunks to the job before resolving `done`; cancellation
 * continues polling for the terminal state but settles `killed` if the run
 * does not reach it within {@link CANCEL_SETTLE_MS}.
 */
function createRunHooks(job: JobHandle, run: RunInput): JobHooks {
  let settled = false
  let resolveDone!: (outcome: JobOutcome) => void
  const done = new Promise<JobOutcome>((resolve) => { resolveDone = resolve })
  const sleeper = createSleeper()
  let cancelReason: string | undefined
  let cancelRequested = false
  let cancelTimer: ReturnType<typeof setTimeout> | undefined
  let cursor = 0
  let pendingGap = false
  let workspace = run.workspace
  let reset = run.reset

  const finish = (outcome: JobOutcome): void => {
    if (settled) return
    settled = true
    if (cancelTimer !== undefined) {
      clearTimeout(cancelTimer)
      cancelTimer = undefined
    }
    run.active.delete(entry)
    sleeper.wake()
    resolveDone(outcome)
  }

  const requestCancel = (reason?: string): void => {
    if (settled) return
    if (reason !== undefined && reason.trim() !== '') cancelReason = reason
    if (!cancelRequested) {
      cancelRequested = true
      cancelTimer = setTimeout(() => {
        finish(runOutcome('cancelled', null, workspace, reset, cancelReason))
      }, CANCEL_SETTLE_MS)
    }
    sendCancel(run.connection, run.sessionId, run.runId, reason)
    sleeper.wake()
  }

  const entry: ActiveRun = {
    dispose: () => {
      if (settled) return
      sendCancel(run.connection, run.sessionId, run.runId, 'plugin teardown')
      finish(runOutcome('cancelled', null, workspace, reset, 'plugin teardown'))
    },
  }
  run.active.add(entry)

  const fail = (message: string): void => {
    finish(runOutcome('error', { type: 'ReadError', message }, workspace, reset, cancelReason))
  }

  const poll = async (): Promise<void> => {
    let failures = 0
    while (!settled) {
      try {
        const raw = await run.connection.callAs(run.sessionId, 'game_python_read', {
          run_id: run.runId,
          cursor,
        })
        if (settled) return
        const read = parseRead(resultValue(raw))
        failures = 0
        if (read.workspace !== undefined) workspace = read.workspace
        if (read.reset !== undefined) reset = read.reset
        if (read.lost) pendingGap = true
        for (const chunk of read.chunks) {
          if (chunk.text.length === 0) continue
          const options: JobAppendOptions = {}
          options.channel = chunk.stream
          if (pendingGap) {
            options.gapBefore = true
            pendingGap = false
          }
          job.append(chunk.text, options)
        }
        const previous = cursor
        cursor = read.nextCursor
        if (read.eof && read.chunks.length === 0) {
          finish(runOutcome(read.status, read.exception, workspace, reset, cancelReason))
          return
        }
        if (read.eof && read.chunks.length > 0 && cursor <= previous) {
          fail('game_python read made no progress')
          return
        }
        if (!read.eof) await sleeper.sleep(POLL_INTERVAL_MS)
      } catch (error: unknown) {
        if (settled) return
        if (error instanceof ControlError) {
          fail(error.message)
          return
        }
        failures += 1
        if (failures >= READ_ATTEMPTS) {
          fail(error instanceof Error ? error.message : String(error))
          return
        }
        await sleeper.sleep(Math.min(READ_MAX_DELAY_MS, POLL_INTERVAL_MS * 2 ** (failures - 1)))
      }
    }
  }

  void poll().catch((error: unknown) => {
    if (settled) return
    fail(error instanceof Error ? error.message : String(error))
  })

  return { done, cancel: requestCancel }
}

/** Recover a start whose response was lost by matching the request id on the current run. */
async function cancelLostStart(
  connection: Ra2yrConnection,
  sessionId: string,
  requestId: string,
): Promise<void> {
  try {
    const current = asRecord(resultValue(await connection.callAs(sessionId, 'game_python_current', {})))
    const runId = current?.run_id
    if (typeof runId === 'string' && runId !== '' && current?.request_id === requestId) {
      await connection.callAs(sessionId, 'game_python_cancel', {
        run_id: runId,
        reason: 'game_python start response was lost',
      })
    }
  } catch {
    // Best effort: the original start failure is what the model sees.
  }
}

/** Cancel a run after local job registration failed. */
async function cancelRun(
  connection: Ra2yrConnection,
  sessionId: string,
  runId: string,
  reason: string,
): Promise<void> {
  try {
    await connection.callAs(sessionId, 'game_python_cancel', { run_id: runId, reason })
  } catch {
    // Best effort: preserve the original registration failure.
  }
}

/** The model-visible cancellation error, matching the stock tool path. */
function toolAborted(): HarnessError {
  const error = new HarnessError('tool call aborted', TOOL_ABORTED)
  error.name = 'AbortError'
  return error
}

/** Build the model-facing tool backed by one job registry and MCP connection. */
function makeGamePythonTool(
  connection: Ra2yrConnection,
  serverName: string,
  registry: JobRegistry,
  active: Set<ActiveRun>,
) {
  return defineTool({
    name: publicName(serverName, 'game_python'),
    description:
      'Run Python against the game seat. Foreground calls wait up to timeout_s (default 120, range 1-600); '
      + 'when that budget expires the script keeps running as a background job instead of being killed. '
      + 'Set run_in_background for an immediate job id. Collect background work with job_output, stop it with '
      + 'job_kill, and list it with job_list. Runs have a 30-minute hard cap. Output is bounded and dropped bytes '
      + 'are marked. Only one script per seat can run at a time; another call fails with run_active. '
      + 'exclusive (default true) holds the seat write lease across the run; use game.exclusive() for a shorter '
      + 'cross-RPC critical section. Do not rely on namespace state across calls: timeouts, cancellation and '
      + 'worker crashes lose it. Provide exactly one of code or file.',
    parameters: {
      code: {
        type: 'string',
        description: 'Python source to execute in the seat worker.',
      },
      file: {
        type: 'string',
        description: 'Workspace-relative Python file to execute; mutually exclusive with code.',
      },
      timeout_s: {
        type: 'number',
        description: 'Foreground wait budget in seconds (default 120, range 1-600). Ignored with run_in_background.',
      },
      reset: {
        type: 'boolean',
        description: 'Restart the worker and clear its namespace before running (default false).',
      },
      run_in_background: {
        type: 'boolean',
        description: 'Return a background job id immediately instead of waiting (default false).',
      },
      exclusive: {
        type: 'boolean',
        description: 'Hold the seat write lease for the whole run (default true); false takes it per RPC.',
      },
      description: {
        type: 'string',
        description: 'Optional job label; defaults to file or the first non-empty code line.',
      },
    },
    output: {
      schema: {
        oneOf: [
          {
            type: 'object',
            additionalProperties: false,
            properties: {
              kind: { type: 'string', required: true, const: 'background' },
              jobId: { type: 'string', required: true },
              label: { type: 'string', required: true },
            },
          },
          {
            type: 'object',
            additionalProperties: false,
            properties: {
              kind: { type: 'string', required: true, const: 'promoted' },
              jobId: { type: 'string', required: true },
              timeoutMs: { type: 'number', required: true },
              output: { type: 'string', required: true },
            },
          },
          {
            type: 'object',
            additionalProperties: false,
            properties: {
              kind: { type: 'string', required: true, const: 'foreground' },
              status: { type: 'string', required: true },
              stdout: { type: 'string', required: true },
              stderr: { type: 'string', required: true },
              exception: { type: 'json', required: true },
              last_call_may_have_submitted: { type: 'boolean', required: true },
              workspace: { type: 'string', required: true },
              reset: { type: 'boolean', required: true },
            },
          },
        ],
      },
      render: (_args, value) => [{ type: 'text', text: renderResult(value as GamePythonResult) }],
    },
    presentCall: args => ({
      card: 'generic',
      title: gamePythonLabel(args),
      kind: 'execute',
    }),
    presentResult: () => ({ card: 'generic' }),
    async execute(args, exec) {
      const agent = exec.agent
      if (agent === undefined) throw new Error('game_python requires an agent session')
      if ((args.code === undefined) === (args.file === undefined)) {
        throw new Error('game_python requires exactly one of code or file')
      }
      if (args.timeout_s !== undefined && (!Number.isFinite(args.timeout_s) || args.timeout_s <= 0)) {
        throw new Error(`invalid timeout_s: expected a positive number, got ${JSON.stringify(args.timeout_s)}`)
      }
      if (exec.signal.aborted) throw toolAborted()
      const timeoutS = Math.min(MAX_TIMEOUT_S, Math.max(MIN_TIMEOUT_S, args.timeout_s ?? DEFAULT_TIMEOUT_S))
      const timeoutMs = Math.round(timeoutS * 1000)
      const reset = args.reset ?? false
      const exclusive = args.exclusive ?? true
      const background = args.run_in_background === true
      const label = gamePythonLabel(args)
      const requestId = randomUUID()
      const sessionId = String(agent.id)
      const startArgs = {
        ...(args.code !== undefined ? { code: args.code } : {}),
        ...(args.file !== undefined ? { file: args.file } : {}),
        reset,
        exclusive,
        request_id: requestId,
      }

      let startValue: unknown
      try {
        const result = await connection.call('game_python_start', startArgs, agent, exec.signal)
        startValue = resultValue(result)
      } catch (error: unknown) {
        if (!(error instanceof ControlError)) {
          await cancelLostStart(connection, sessionId, requestId)
        }
        throw error
      }
      const start = parseStart(startValue)

      let jobId: JobId
      try {
        jobId = registry.start({
          kind: 'game_python',
          label,
          owner: agent.id,
          toolCall: { callId: exec.callId, rootCallId: exec.rootCallId },
          outputLimitBytes: OUTPUT_LIMIT_BYTES,
          run: job => createRunHooks(job, {
            connection,
            sessionId,
            runId: start.runId,
            workspace: start.workspace,
            reset: start.reset,
            active,
          }),
        })
      } catch (error: unknown) {
        await cancelRun(connection, sessionId, start.runId, 'game_python job registration failed')
        throw error
      }

      if (background) {
        return { kind: 'background' as const, jobId: String(jobId), label }
      }

      const owner = agent.id
      let view: JobView
      try {
        view = await registry.wait(jobId, timeoutMs, owner, exec.signal)
      } catch {
        registry.kill(jobId, owner, 'tool call aborted')
        try {
          const settled = await registry.wait(jobId, Math.max(timeoutMs, CANCEL_SETTLE_MS), owner)
          if (isTerminal(settled.status)) registry.remove(jobId, owner)
        } catch {
          // The job may already be gone; the caller still gets the abort.
        }
        throw toolAborted()
      }

      if (view.status === 'running' || view.status === 'stopping') {
        const read = registry.read(jobId, owner)
        return {
          kind: 'promoted' as const,
          jobId: String(jobId),
          timeoutMs,
          output: renderChunks(read.chunks, read.lossy, read.job.output.spillPaths ?? []),
        }
      }

      const read = registry.read(jobId, owner)
      registry.remove(jobId, owner)
      const { stdout, stderr } = aggregateChunks(read.chunks)
      const terminal = parseTerminalPayload(
        read.result,
        fallbackTerminal(view, start.workspace, start.reset),
      )
      return {
        kind: 'foreground' as const,
        status: terminal.status,
        stdout,
        stderr,
        exception: terminal.exception,
        last_call_may_have_submitted: terminal.last_call_may_have_submitted,
        workspace: terminal.workspace,
        reset: terminal.reset,
      }
    },
  })
}

/**
 * Publish the game_python adapter when a job registry is composed.
 * @param ctx - preset-scope context carrying tools and the shared connection.
 * @param config - MCP namespace used for the public tool name.
 */
export function apply(ctx: Context, config: Config = {}): void {
  const serverName = config.serverName ?? DEFAULT_SERVER_NAME
  if (ctx.get('jobs') === undefined) {
    ctx.logger.error(
      `dsh-ra2yr-agent(${serverName}): game_python unpublished: ctx.jobs is unavailable `
      + '(mount @deepseek-ai/dsh-tool-jobs)')
  }
  ctx.inject(['jobs'], (jobCtx) => {
    const registry = jobCtx.jobs
    const active = new Set<ActiveRun>()
    const unregister = ctx.tools.register(
      makeGamePythonTool(ctx.ra2yrConnection, serverName, registry, active))
    jobCtx.effect(() => () => {
      unregister()
      for (const run of [...active]) run.dispose()
      active.clear()
    }, 'ra2yr-game-python.jobs')
  })
}
