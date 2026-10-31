/** Bounded, best-effort host lifecycle telemetry. No payloads or error text are persisted. */
import { randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { lstat, mkdir, open, opendir, rename, rmdir, unlink } from 'node:fs/promises';
import { dirname, isAbsolute, join, resolve, sep } from 'node:path';
const token = (value) => typeof value === 'string'
    && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(value);
const phases = new Set(['command.start', 'command.end', 'connection.start', 'connection.ready',
    'connection.error', 'connection.closed', 'process.start', 'process.exit', 'query.summary']);
const results = new Set(['ok', 'error', 'cancelled', 'timeout', 'started', 'closed', 'unknown']);
const errors = new Set(['connect_failed', 'transport_error', 'tool_error', 'tool_failed',
    'spawn_failed', 'timeout', 'cancelled']);
/** A separate trace per operation; never a model-supplied argument. */
export const newTraceId = () => randomUUID();
/** Check all existing ancestors, including dangling symlinks, without creating directories. */
async function noSymlinks(path) {
    let current = path;
    for (;;) {
        try {
            if ((await lstat(current)).isSymbolicLink())
                throw new Error('unsafe log location');
        }
        catch (error) {
            if (error.code !== 'ENOENT')
                throw error;
        }
        const parent = dirname(current);
        if (parent === current)
            return;
        current = parent;
    }
}
/** Count ordinary files only; never follow symlink entries or remove historical runs. */
async function logBytes(directory) {
    let total = 0;
    for await (const entry of await opendir(directory)) {
        if (entry.name === '.quota-lock')
            continue;
        const path = join(directory, entry.name);
        const stat = await lstat(path);
        if (stat.isSymbolicLink())
            continue;
        if (stat.isDirectory())
            total += await logBytes(path);
        else if (stat.isFile())
            total += stat.size;
    }
    return total;
}
/** The caller never awaits emit; failures are observable only through stats/explicit export. */
export class HostLogger {
    context;
    enabled;
    diagnostics;
    quietQueries;
    #home;
    #limits;
    #warn;
    #warned = false;
    #queue = [];
    #inFlight = 0;
    #draining;
    #failure;
    #dropped = 0;
    #quotaDropped = 0;
    #lockDropped = 0;
    #written = 0;
    constructor(env = process.env, options = {}) {
        this.#home = env.RA2YR_AGENT_HOME === '' ? undefined : env.RA2YR_AGENT_HOME;
        this.enabled = this.#home !== undefined;
        this.context = Object.freeze({
            run_id: token(env.RA2YR_RUN_ID) ? env.RA2YR_RUN_ID : randomUUID(),
            seat: token(env.RA2YR_SEAT) ? env.RA2YR_SEAT : 'host',
            instance_id: `host-${process.pid}-${randomUUID().slice(0, 8)}`,
            build_id: token(env.RA2YR_BUILD_ID) ? env.RA2YR_BUILD_ID : null,
        });
        this.#limits = { maxFileBytes: 8 * 1024 * 1024, maxFiles: 4, maxQueue: 1024,
            maxTotalBytes: 512 * 1024 * 1024, maxRecordBytes: 4096, diagnostics: false, ...options };
        for (const key of ['maxFileBytes', 'maxFiles', 'maxQueue', 'maxTotalBytes', 'maxRecordBytes']) {
            if (!Number.isSafeInteger(this.#limits[key]) || this.#limits[key] < 1) {
                throw new Error('invalid host log limit');
            }
        }
        this.diagnostics = this.#limits.diagnostics;
        this.quietQueries = options.quietQueries ?? env.RA2YR_HOST_LOG_QUERIES === 'errors';
        this.#warn = options.warn ?? (() => { process.stderr.write('ra2yr host logging unavailable; inspect explicit diagnostics\n'); });
    }
    /** Correlation inherited by child processes; no HOME is synthesized. */
    childEnvironment(traceId, instanceId) {
        return { RA2YR_RUN_ID: this.context.run_id, RA2YR_SEAT: this.context.seat,
            RA2YR_TRACE_ID: token(traceId) ? traceId : newTraceId(),
            RA2YR_INSTANCE_ID: token(instanceId) ? instanceId : this.context.instance_id };
    }
    stats() {
        return { written: this.#written, dropped: this.#dropped, quotaDropped: this.#quotaDropped,
            lockDropped: this.#lockDropped, failed: this.#failure !== undefined };
    }
    #warning() {
        if (this.#warned)
            return;
        this.#warned = true;
        queueMicrotask(() => {
            try {
                this.#warn();
            }
            catch { /* Telemetry warnings cannot affect the operation. */ }
        });
    }
    emit(event) {
        if (!this.enabled || (event.phase === 'query.summary' && !this.diagnostics))
            return;
        if (this.#failure !== undefined || this.#queue.length + this.#inFlight >= this.#limits.maxQueue) {
            this.#dropped += 1;
            this.#warning();
            return;
        }
        // Copy a fixed field allowlist, never spread caller data into the record.
        const record = {
            schema_version: 1, wall_time: new Date().toISOString(), mono_ns: process.hrtime.bigint().toString(),
            ...this.context, trace_id: token(event.trace_id) ? event.trace_id : null,
            process_id: event.process_id === null ? null
                : Number.isSafeInteger(event.process_id) ? event.process_id : process.pid,
            instance_id: token(event.instance_id) ? event.instance_id : this.context.instance_id,
            component: ['host', 'mcp', 'prepare'].includes(event.component) ? event.component : 'host',
            phase: phases.has(event.phase) ? event.phase : 'connection.error',
            command: token(event.command) ? event.command : null,
            result: results.has(event.result ?? '') ? event.result : null,
            error_code: errors.has(event.error_code ?? '') ? event.error_code : null,
        };
        if (event.exit_code === null || Number.isSafeInteger(event.exit_code))
            record.exit_code = event.exit_code;
        if (event.signal === null || (typeof event.signal === 'string' && /^SIG[A-Z0-9]{1,12}$/.test(event.signal))) {
            record.signal = event.signal;
        }
        if (event.reason === 'unavailable')
            record.reason = 'unavailable';
        for (const key of ['duration_ms', 'content_count']) {
            if (typeof event[key] === 'number' && Number.isFinite(event[key]) && event[key] >= 0)
                record[key] = event[key];
        }
        const line = `${JSON.stringify(record)}\n`;
        if (Buffer.byteLength(line) > Math.min(this.#limits.maxRecordBytes, this.#limits.maxFileBytes)) {
            this.#dropped += 1;
            this.#warning();
            return;
        }
        this.#queue.push(line);
        this.#schedule();
    }
    #schedule() {
        if (this.#draining !== undefined)
            return;
        this.#draining = Promise.resolve().then(async () => {
            while (this.#queue.length > 0) {
                const batch = this.#queue.splice(0, 128);
                this.#inFlight = batch.length;
                try {
                    await this.#write(batch);
                }
                catch {
                    this.#failure = new Error('host log write failed');
                    this.#dropped += batch.length + this.#queue.length;
                    this.#queue = [];
                    this.#warning();
                }
                finally {
                    this.#inFlight = 0;
                }
            }
        }).finally(() => {
            this.#draining = undefined;
            if (this.#queue.length > 0)
                this.#schedule();
        });
    }
    async #location() {
        const home = this.#home;
        if (home === undefined || !isAbsolute(home) || home.includes('\0') || home.split(sep).includes('..')) {
            throw new Error('invalid explicit RA2YR_AGENT_HOME');
        }
        const logs = join(resolve(home), 'logs');
        const directory = join(logs, this.context.run_id, this.context.seat, this.context.instance_id);
        await noSymlinks(directory);
        return { logs, directory, path: join(directory, 'host.jsonl') };
    }
    async #write(batch) {
        const { logs, directory, path } = await this.#location();
        await mkdir(logs, { recursive: true, mode: 0o700 });
        await noSymlinks(logs);
        const lock = join(logs, '.quota-lock');
        try {
            await mkdir(lock, { mode: 0o700 });
        }
        catch (error) {
            if (error.code !== 'EEXIST')
                throw error;
            this.#dropped += batch.length;
            this.#lockDropped += batch.length;
            this.#warning();
            return;
        }
        try {
            let total = await logBytes(logs);
            if (total >= this.#limits.maxTotalBytes) {
                this.#dropped += batch.length;
                this.#quotaDropped += batch.length;
                this.#warning();
                return;
            }
            await mkdir(directory, { recursive: true, mode: 0o700 });
            await noSymlinks(directory);
            const sizes = [];
            for (let index = 0; index < this.#limits.maxFiles; index += 1) {
                const file = index === 0 ? path : `${path}.${index}`;
                try {
                    const stat = await lstat(file);
                    if (!stat.isFile() || stat.isSymbolicLink())
                        throw new Error('unsafe log file');
                    sizes.push(stat.size);
                }
                catch (error) {
                    if (error.code !== 'ENOENT')
                        throw error;
                    sizes.push(0);
                }
            }
            for (const line of batch) {
                const bytes = Buffer.byteLength(line);
                const rotates = sizes[0] + bytes > this.#limits.maxFileBytes;
                const oldest = rotates ? sizes[this.#limits.maxFiles - 1] : 0;
                if (total - oldest + bytes > this.#limits.maxTotalBytes) {
                    this.#dropped += 1;
                    this.#quotaDropped += 1;
                    this.#warning();
                    continue;
                }
                if (rotates) {
                    for (let index = this.#limits.maxFiles - 1; index >= 0; index -= 1) {
                        const file = index === 0 ? path : `${path}.${index}`;
                        try {
                            if (index === this.#limits.maxFiles - 1)
                                await unlink(file);
                            else
                                await rename(file, `${path}.${index + 1}`);
                        }
                        catch (error) {
                            if (error.code !== 'ENOENT')
                                throw error;
                        }
                    }
                    total -= oldest;
                    sizes.pop();
                    sizes.unshift(0);
                }
                await noSymlinks(directory);
                const handle = await open(path, constants.O_APPEND | constants.O_CREAT | constants.O_WRONLY | constants.O_NOFOLLOW, 0o600);
                try {
                    await handle.writeFile(line, 'utf8');
                }
                finally {
                    await handle.close();
                }
                total += bytes;
                sizes[0] = sizes[0] + bytes;
                this.#written += 1;
            }
        }
        finally {
            await rmdir(lock);
        }
    }
    /** Drain best-effort logging without propagating failures into command execution. */
    async flush() {
        while (this.#draining !== undefined)
            await this.#draining;
    }
    /** Explicit diagnostics must report disabled/failed logging instead of pretending success. */
    async export() {
        await this.flush();
        if (!this.enabled)
            throw new Error('RA2YR_AGENT_HOME is not configured; host logs are disabled');
        if (this.#failure !== undefined)
            throw this.#failure;
        const { path } = await this.#location();
        const chunks = [];
        for (let index = this.#limits.maxFiles - 1; index >= 0; index -= 1) {
            const file = index === 0 ? path : `${path}.${index}`;
            try {
                const stat = await lstat(file);
                if (!stat.isFile() || stat.isSymbolicLink() || stat.size > this.#limits.maxFileBytes) {
                    throw new Error('unsafe host log export');
                }
                const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW);
                try {
                    chunks.push(await handle.readFile('utf8'));
                }
                finally {
                    await handle.close();
                }
            }
            catch (error) {
                if (error.code !== 'ENOENT')
                    throw error;
            }
        }
        return { context: this.context, jsonl: chunks.join(''), stats: this.stats() };
    }
}
let shared;
/** Reuse one host instance across MCP reconnects and preparation commands. */
export function hostLogger() {
    return shared ??= new HostLogger();
}
