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
import { type HostLogger } from './host-log.ts';
import { type PrepareProgress, type PrepareStepId } from './prepare-progress.ts';
/** Lifecycle of the preparation job. */
export type PrepareState = 'idle' | 'running' | 'succeeded' | 'failed' | 'timeout';
/** One invocation: argv, working directory, and how long it may run. */
export interface PreparePlan {
    readonly command: readonly string[];
    readonly cwd: string;
    readonly timeoutMs: number;
    readonly stages?: readonly PrepareStepId[];
}
/** The polled view of the job. */
export interface PrepareSnapshot {
    state: PrepareState;
    startedAt: number | null;
    finishedAt: number | null;
    durationMs: number | null;
    exitCode: number | null;
    /** Last bytes of each stream, enough to show the failure reason. */
    stdout: string;
    stderr: string;
    message: string | null;
    progress: PrepareProgress;
}
export declare class PrepareRunner {
    #private;
    constructor(logger?: HostLogger);
    /** The current job, or the last finished one. */
    snapshot(): PrepareSnapshot;
    /** Whether a job is in flight; also the answer for a refused start. */
    get running(): boolean;
    /**
     * Start one preparation.
     * @param plan - argv, working directory and timeout.
     * @param onSettled - called once when the job finishes, with its outcome.
     * @returns false when a job is already running.
     */
    start(plan: PreparePlan, onSettled?: (snapshot: PrepareSnapshot) => void): boolean;
    /** Stop the running job, if any, and forget it. */
    dispose(): void;
}
