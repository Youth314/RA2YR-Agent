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
import { spawn } from 'node:child_process';
import { hostLogger, newTraceId } from "./host-log.js";
import { PrepareProgressTracker } from "./prepare-progress.js";
/** How much of each stream is retained. */
const TAIL_CHARS = 8192;
const IDLE = {
    state: 'idle',
    startedAt: null,
    finishedAt: null,
    durationMs: null,
    exitCode: null,
    stdout: '',
    stderr: '',
    message: null,
    progress: { steps: [], detail: null },
};
/** Keep the tail of a growing stream instead of buffering all of it. */
function appendTail(current, chunk) {
    const next = current + chunk;
    return next.length > TAIL_CHARS ? next.slice(next.length - TAIL_CHARS) : next;
}
export class PrepareRunner {
    #child = null;
    #timer = null;
    #snapshot = IDLE;
    #progress = new PrepareProgressTracker();
    #onSettled;
    #logger;
    #operation;
    constructor(logger) {
        this.#logger = logger;
    }
    /** The current job, or the last finished one. */
    snapshot() {
        return this.#snapshot;
    }
    /** Whether a job is in flight; also the answer for a refused start. */
    get running() {
        return this.#snapshot.state === 'running';
    }
    /**
     * Start one preparation.
     * @param plan - argv, working directory and timeout.
     * @param onSettled - called once when the job finishes, with its outcome.
     * @returns false when a job is already running.
     */
    start(plan, onSettled) {
        if (this.#child !== null)
            return false;
        const [program, ...args] = plan.command;
        if (program === undefined)
            throw new Error('prepare plan has no command');
        this.#onSettled = onSettled;
        const logger = this.#logger ??= hostLogger();
        const traceId = newTraceId();
        const instanceId = `prepare-${newTraceId()}`;
        this.#operation = { traceId, instanceId, pid: null, started: performance.now() };
        logger.emit({ component: 'prepare', phase: 'command.start', command: 'prepare_game',
            trace_id: traceId, instance_id: instanceId, result: 'started' });
        const startedAt = Date.now();
        this.#progress = new PrepareProgressTracker(plan.stages);
        this.#snapshot = {
            state: 'running', startedAt, finishedAt: null, durationMs: null,
            exitCode: null, stdout: '', stderr: '', message: null, progress: this.#progress.snapshot(),
        };
        let child;
        try {
            child = spawn(program, args, { cwd: plan.cwd, stdio: ['ignore', 'pipe', 'pipe'],
                env: { ...process.env, ...logger.childEnvironment(traceId, instanceId) } });
        }
        catch (error) {
            this.#settle('failed', null, error instanceof Error ? error.message : String(error));
            return true;
        }
        this.#child = child;
        this.#operation.pid = child.pid ?? null;
        const pid = child.pid ?? null;
        child.once('spawn', () => {
            logger.emit({ component: 'prepare', phase: 'process.start', command: 'prepare_game',
                trace_id: traceId, instance_id: instanceId, process_id: pid, result: 'started' });
        });
        child.once('exit', (code, signal) => {
            logger.emit({ component: 'prepare', phase: 'process.exit', command: 'prepare_game',
                trace_id: traceId, instance_id: instanceId, process_id: pid, exit_code: code,
                signal, result: code === 0 ? 'ok' : 'error' });
        });
        child.stdout?.setEncoding('utf8');
        child.stderr?.setEncoding('utf8');
        child.stdout?.on('data', (chunk) => {
            if (this.#child !== child)
                return;
            this.#progress.push(chunk);
            this.#snapshot = { ...this.#snapshot, stdout: appendTail(this.#snapshot.stdout, chunk),
                progress: this.#progress.snapshot() };
        });
        child.stderr?.on('data', (chunk) => {
            if (this.#child !== child)
                return;
            this.#snapshot = { ...this.#snapshot, stderr: appendTail(this.#snapshot.stderr, chunk) };
        });
        this.#timer = setTimeout(() => {
            if (this.#child !== child)
                return;
            this.#settle('timeout', null, `准备超过 ${Math.round(plan.timeoutMs / 1000)} 秒，已终止`);
            child.kill('SIGKILL');
        }, plan.timeoutMs);
        child.on('error', (error) => {
            if (this.#child === child)
                this.#settle('failed', null, error.message);
        });
        child.on('close', (code) => {
            if (this.#child !== child || this.#snapshot.state !== 'running')
                return;
            this.#settle(code === 0 ? 'succeeded' : 'failed', code, code === 0 ? null : `准备脚本以退出码 ${String(code)} 结束`);
        });
        return true;
    }
    /** Stop the running job, if any, and forget it. */
    dispose() {
        if (this.#timer !== null)
            clearTimeout(this.#timer);
        this.#timer = null;
        const child = this.#child;
        if (child !== null) {
            this.#settle('failed', null, '准备任务已随插件停止');
            child.kill('SIGKILL');
        }
    }
    /** Record the outcome once; later events for the same job are ignored. */
    #settle(state, exitCode, message) {
        if (this.#timer !== null)
            clearTimeout(this.#timer);
        this.#timer = null;
        this.#child = null;
        const operation = this.#operation;
        this.#operation = undefined;
        if (operation !== undefined) {
            this.#logger?.emit({ component: 'prepare', phase: 'command.end', command: 'prepare_game',
                trace_id: operation.traceId, instance_id: operation.instanceId, process_id: operation.pid,
                duration_ms: performance.now() - operation.started, exit_code: exitCode,
                result: state === 'succeeded' ? 'ok' : state === 'timeout' ? 'timeout' : 'error',
                ...(state === 'succeeded' ? {} : { error_code: state === 'timeout' ? 'timeout'
                        : operation.pid === null ? 'spawn_failed' : 'tool_failed' }) });
        }
        const finishedAt = Date.now();
        const startedAt = this.#snapshot.startedAt;
        this.#snapshot = {
            ...this.#snapshot,
            state,
            finishedAt,
            durationMs: startedAt === null ? null : finishedAt - startedAt,
            exitCode,
            message,
            progress: this.#progress.finish(state),
        };
        const settled = this.#onSettled;
        this.#onSettled = undefined;
        settled?.(this.#snapshot);
    }
}
