/**
 * Runs one preparation script at a time and keeps its outcome for the page.
 *
 * Preparation rewrites an entire game directory and can take minutes, so it is
 * a background job behind a polled snapshot rather than one long request: a
 * browser tab that closes must not cancel a half-written directory, and the
 * page must still be able to read the result afterwards.
 *
 * @module dsh-ra2yr-agent/prepare-runner
 */

import { spawn, type ChildProcess } from 'node:child_process'
import { PrepareProgressTracker, type PrepareProgress, type PrepareStepId } from './prepare-progress.ts'

/** Lifecycle of the preparation job. */
export type PrepareState = 'idle' | 'running' | 'succeeded' | 'failed' | 'timeout'

/** One invocation: argv, working directory, and how long it may run. */
export interface PreparePlan {
  readonly command: readonly string[]
  readonly cwd: string
  readonly timeoutMs: number
  readonly stages?: readonly PrepareStepId[]
}

/** The polled view of the job. */
export interface PrepareSnapshot {
  state: PrepareState
  startedAt: number | null
  finishedAt: number | null
  durationMs: number | null
  exitCode: number | null
  /** Last bytes of each stream, enough to show the failure reason. */
  stdout: string
  stderr: string
  message: string | null
  progress: PrepareProgress
}

/** How much of each stream is retained. */
const TAIL_CHARS = 8192

const IDLE: PrepareSnapshot = {
  state: 'idle',
  startedAt: null,
  finishedAt: null,
  durationMs: null,
  exitCode: null,
  stdout: '',
  stderr: '',
  message: null,
  progress: { steps: [], detail: null },
}

/** Keep the tail of a growing stream instead of buffering all of it. */
function appendTail(current: string, chunk: string): string {
  const next = current + chunk
  return next.length > TAIL_CHARS ? next.slice(next.length - TAIL_CHARS) : next
}

export class PrepareRunner {
  #child: ChildProcess | null = null
  #timer: ReturnType<typeof setTimeout> | null = null
  #snapshot: PrepareSnapshot = IDLE
  #progress = new PrepareProgressTracker()
  #onSettled: ((snapshot: PrepareSnapshot) => void) | undefined

  /** The current job, or the last finished one. */
  snapshot(): PrepareSnapshot {
    return this.#snapshot
  }

  /** Whether a job is in flight; also the answer for a refused start. */
  get running(): boolean {
    return this.#snapshot.state === 'running'
  }

  /**
   * Start one preparation.
   * @param plan - argv, working directory and timeout.
   * @param onSettled - called once when the job finishes, with its outcome.
   * @returns false when a job is already running.
   */
  start(plan: PreparePlan, onSettled?: (snapshot: PrepareSnapshot) => void): boolean {
    if (this.#child !== null) return false
    const [program, ...args] = plan.command
    if (program === undefined) throw new Error('prepare plan has no command')
    this.#onSettled = onSettled
    const startedAt = Date.now()
    this.#progress = new PrepareProgressTracker(plan.stages)
    this.#snapshot = {
      state: 'running', startedAt, finishedAt: null, durationMs: null,
      exitCode: null, stdout: '', stderr: '', message: null, progress: this.#progress.snapshot(),
    }
    let child: ChildProcess
    try {
      child = spawn(program, args, { cwd: plan.cwd, stdio: ['ignore', 'pipe', 'pipe'] })
    } catch (error: unknown) {
      this.#settle('failed', null, error instanceof Error ? error.message : String(error))
      return true
    }
    this.#child = child
    child.stdout?.setEncoding('utf8')
    child.stderr?.setEncoding('utf8')
    child.stdout?.on('data', (chunk: string) => {
      if (this.#child !== child) return
      this.#progress.push(chunk)
      this.#snapshot = { ...this.#snapshot, stdout: appendTail(this.#snapshot.stdout, chunk),
        progress: this.#progress.snapshot() }
    })
    child.stderr?.on('data', (chunk: string) => {
      if (this.#child !== child) return
      this.#snapshot = { ...this.#snapshot, stderr: appendTail(this.#snapshot.stderr, chunk) }
    })
    this.#timer = setTimeout(() => {
      if (this.#child !== child) return
      this.#settle('timeout', null, `准备超过 ${Math.round(plan.timeoutMs / 1000)} 秒，已终止`)
      child.kill('SIGKILL')
    }, plan.timeoutMs)
    child.on('error', (error: Error) => {
      if (this.#child === child) this.#settle('failed', null, error.message)
    })
    child.on('close', (code: number | null) => {
      if (this.#child !== child || this.#snapshot.state !== 'running') return
      this.#settle(code === 0 ? 'succeeded' : 'failed', code, code === 0 ? null : `准备脚本以退出码 ${String(code)} 结束`)
    })
    return true
  }

  /** Stop the running job, if any, and forget it. */
  dispose(): void {
    if (this.#timer !== null) clearTimeout(this.#timer)
    this.#timer = null
    const child = this.#child
    if (child !== null) {
      this.#settle('failed', null, '准备任务已随插件停止')
      child.kill('SIGKILL')
    }
  }

  /** Record the outcome once; later events for the same job are ignored. */
  #settle(state: 'succeeded' | 'failed' | 'timeout', exitCode: number | null, message: string | null): void {
    if (this.#timer !== null) clearTimeout(this.#timer)
    this.#timer = null
    this.#child = null
    const finishedAt = Date.now()
    const startedAt = this.#snapshot.startedAt
    this.#snapshot = {
      ...this.#snapshot,
      state,
      finishedAt,
      durationMs: startedAt === null ? null : finishedAt - startedAt,
      exitCode,
      message,
      progress: this.#progress.finish(state),
    }
    const settled = this.#onSettled
    this.#onSettled = undefined
    settled?.(this.#snapshot)
  }
}
