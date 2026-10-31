export interface LogContext {
    run_id: string;
    seat: string;
    instance_id: string;
    build_id: string | null;
}
export interface HostLogEvent {
    component: 'host' | 'mcp' | 'prepare';
    phase: 'command.start' | 'command.end' | 'connection.start' | 'connection.ready' | 'connection.error' | 'connection.closed' | 'process.start' | 'process.exit' | 'query.summary';
    command?: string;
    trace_id?: string;
    instance_id?: string;
    process_id?: number | null;
    result?: 'ok' | 'error' | 'cancelled' | 'timeout' | 'started' | 'closed' | 'unknown';
    error_code?: 'connect_failed' | 'transport_error' | 'tool_error' | 'tool_failed' | 'spawn_failed' | 'timeout' | 'cancelled';
    exit_code?: number | null;
    signal?: string | null;
    reason?: 'unavailable';
    duration_ms?: number;
    content_count?: number;
}
export interface HostLogOptions {
    maxFileBytes?: number;
    maxFiles?: number;
    maxQueue?: number;
    maxTotalBytes?: number;
    maxRecordBytes?: number;
    diagnostics?: boolean;
    /** Suppress successful read-only calls; failures are always recorded. */
    quietQueries?: boolean;
    warn?: () => void;
}
/** A separate trace per operation; never a model-supplied argument. */
export declare const newTraceId: () => string;
/** The caller never awaits emit; failures are observable only through stats/explicit export. */
export declare class HostLogger {
    #private;
    readonly context: Readonly<LogContext>;
    readonly enabled: boolean;
    readonly diagnostics: boolean;
    readonly quietQueries: boolean;
    constructor(env?: NodeJS.ProcessEnv, options?: HostLogOptions);
    /** Correlation inherited by child processes; no HOME is synthesized. */
    childEnvironment(traceId: string, instanceId: string): Record<string, string>;
    stats(): {
        written: number;
        dropped: number;
        quotaDropped: number;
        lockDropped: number;
        failed: boolean;
    };
    emit(event: HostLogEvent): void;
    /** Drain best-effort logging without propagating failures into command execution. */
    flush(): Promise<void>;
    /** Explicit diagnostics must report disabled/failed logging instead of pretending success. */
    export(): Promise<{
        context: Readonly<LogContext>;
        jsonl: string;
        stats: ReturnType<HostLogger['stats']>;
    }>;
}
/** Reuse one host instance across MCP reconnects and preparation commands. */
export declare function hostLogger(): HostLogger;
