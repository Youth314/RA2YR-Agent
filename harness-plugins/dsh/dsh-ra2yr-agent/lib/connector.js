/**
 * One MCP connection, owned by the profile-root row.
 *
 * The stock bridge keeps its SDK client private and drops
 * `notifications/message`, so this module opens its own connection. It does not
 * register tools: a preset row publishes the subset that preset is allowed to
 * see, which is what lets two presets share one child process.
 *
 * @module dsh-ra2yr-agent/connector
 */
import { scrubbedParentEnv } from '@deepseek-ai/dsh-subprocess';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { LoggingMessageNotificationParamsSchema } from '@modelcontextprotocol/core';
import { runtimeLocationEnv } from "./config-surface.js";
import { hostLogger, newTraceId } from "./host-log.js";
import { resolveAgentRoot } from "./repo-location.js";
/** Metadata key the server reads the calling session from. */
export const CLIENT_META = 'ra2yr/client';
/** Metadata key naming the session workspace `game_python` may use. */
export const WORKSPACE_META = 'ra2yr/workspace';
/**
 * Readable message for an aborted MCP call.
 *
 * The SDK rejects with `String(reason)`, so an object reason such as the
 * bridge's `{ kind: 'user' }` would otherwise surface as `[object Object]`.
 * @param signal - the aborted call's signal, when there is one.
 * @returns the message the model should see instead.
 */
export function cancelledMessage(signal) {
    const kind = signal?.reason?.kind;
    return typeof kind === 'string' ? `MCP tool call cancelled (${kind})` : 'MCP tool call cancelled';
}
/** Build the transport selected by config. */
function createTransport(config, logger, traceId, instanceId, onStarted) {
    if (config.transport === 'streamable-http') {
        return new StreamableHTTPClientTransport(new URL(config.url), {
            requestInit: { headers: config.headers },
        });
    }
    const cwd = resolveAgentRoot(config.cwd, process.env.RA2YR_AGENT_ROOT, config.args);
    return new class extends StdioClientTransport {
        async start() {
            await super.start();
            onStarted(this.pid);
        }
    }({
        command: config.command,
        args: config.args,
        cwd,
        env: { ...scrubbedParentEnv(), ...runtimeLocationEnv(), ...config.env,
            ...logger.childEnvironment(traceId, instanceId) },
        // Keep untrusted diagnostic output in memory, never automatic log records.
        stderr: 'pipe',
    });
}
/** Bound the initial handshake; an unresponsive child must not stall the Host. */
async function connectWithTimeout(client, transport, timeoutMs, serverName) {
    let timer;
    const timeout = new Promise((_resolve, reject) => {
        timer = setTimeout(() => {
            reject(new Error(`MCP server ${serverName} did not answer initialize within ${String(timeoutMs)}ms`));
        }, timeoutMs);
    });
    try {
        await Promise.race([client.connect(transport), timeout]);
    }
    catch (error) {
        try {
            await client.close();
        }
        catch { /* already closed */ }
        throw error;
    }
    finally {
        if (timer !== undefined)
            clearTimeout(timer);
    }
}
/** Retain bounded, untrusted stderr only in memory for an explicit diagnostic read. */
function createStderrTail() {
    let tail = '';
    return {
        attach(stream) {
            stream?.on('data', (chunk) => {
                tail = (tail + String(chunk)).slice(-8192);
            });
            stream?.on('error', () => { });
        },
        snapshot: () => tail,
    };
}
/**
 * Open the connection once.
 *
 * `notifications/message` params go straight to `onEvent`; a throwing handler
 * is logged instead of breaking the transport. A successful `connect_seat`
 * reports the calling session to `onSeatBound`, so its queue starts clean.
 * @param ctx - plugin context owning the child process.
 * @param config - resolved server config.
 * @param onEvent - receiver for each notification's params.
 * @param onSeatBound - receiver for the session that bound a seat.
 * @returns the live connection handle.
 */
/** The session's working directory, when the profile provides one. */
function workspaceOf(ctx, agent) {
    try {
        const service = ctx.get('workingDirectory');
        const path = service?.get(agent.session);
        return typeof path === 'string' && path !== '' ? path : undefined;
    }
    catch {
        return undefined;
    }
}
export async function open(ctx, config, onEvent, onSeatBound = () => { }, onClose = () => { }, logger = hostLogger()) {
    const connectionTrace = newTraceId();
    const instanceId = `mcp-${newTraceId()}`;
    const client = new Client({ name: 'dsh-ra2yr-agent', version: '0.1.0' }, { capabilities: {} });
    client.setNotificationHandler('notifications/message', { params: LoggingMessageNotificationParamsSchema }, (params) => {
        try {
            onEvent(params);
        }
        catch {
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): event handler failed`);
        }
    });
    logger.emit({ component: 'mcp', phase: 'connection.start', trace_id: connectionTrace,
        instance_id: instanceId, result: 'started' });
    let pid = null;
    const transport = createTransport(config, logger, connectionTrace, instanceId, (startedPid) => {
        pid = startedPid;
        logger.emit({ component: 'mcp', phase: 'process.start', trace_id: connectionTrace,
            instance_id: instanceId, process_id: pid, result: 'started' });
    });
    const tail = createStderrTail();
    if (transport instanceof StdioClientTransport)
        tail.attach(transport.stderr);
    let exitReported = false;
    client.onclose = () => {
        logger.emit({ component: 'mcp', phase: 'connection.closed', trace_id: connectionTrace,
            instance_id: instanceId, process_id: pid, result: 'closed' });
        if (transport instanceof StdioClientTransport && !exitReported) {
            exitReported = true;
            // The SDK exposes pid, not the child's exit code or signal. Do not inspect private fields.
            logger.emit({ component: 'mcp', phase: 'process.exit', trace_id: connectionTrace,
                instance_id: instanceId, process_id: pid, result: 'unknown', exit_code: null,
                signal: null, reason: 'unavailable' });
        }
        onClose();
    };
    client.onerror = () => {
        logger.emit({ component: 'mcp', phase: 'connection.error', trace_id: connectionTrace,
            instance_id: instanceId, process_id: pid, result: 'error', error_code: 'transport_error' });
    };
    try {
        await connectWithTimeout(client, transport, config.startupTimeoutMs ?? 15_000, config.serverName);
        logger.emit({ component: 'mcp', phase: 'connection.ready', trace_id: connectionTrace,
            instance_id: instanceId, process_id: pid, result: 'ok' });
    }
    catch (error) {
        logger.emit({ component: 'mcp', phase: 'connection.error', trace_id: connectionTrace,
            instance_id: instanceId, process_id: pid, result: 'error', error_code: 'connect_failed' });
        throw error;
    }
    const serverText = client.getInstructions()?.trimEnd() ?? '';
    const instructions = serverText === ''
        ? ''
        : `### MCP server: ${config.serverName}\n\n${serverText}`;
    let tools = (await client.listTools(undefined, { cacheMode: 'refresh' })).tools;
    let closed = false;
    const toolListeners = new Set();
    const refreshTools = async () => {
        try {
            tools = (await client.listTools(undefined, { cacheMode: 'refresh' })).tools;
            for (const listener of [...toolListeners]) {
                try {
                    listener(tools);
                }
                catch { /* one preset must not break the rest */ }
            }
        }
        catch (error) {
            logger.emit({ component: 'mcp', phase: 'connection.error', trace_id: connectionTrace,
                instance_id: instanceId, result: 'error', error_code: 'tool_failed' });
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): tool refresh failed: ${String(error)}`);
        }
    };
    client.fallbackNotificationHandler = async (notification) => {
        if (notification.method === 'notifications/tools/list_changed')
            await refreshTools();
    };
    const invoke = async (caller, agent, name, args, signal, workspace) => {
        const traceId = newTraceId();
        const started = performance.now();
        const query = /^(?:get_|list_|query_|read_|inspect_|describe_)/.test(name);
        const logSuccess = !query || !logger.quietQueries;
        const context = { component: 'mcp', trace_id: traceId, instance_id: instanceId,
            process_id: pid, command: name };
        if (logSuccess)
            logger.emit({ ...context, phase: 'command.start', result: 'started' });
        try {
            const tool = tools.find(candidate => candidate.name === name);
            const result = await client.callTool({ name, arguments: args,
                _meta: { [CLIENT_META]: caller, ra2yr_trace_id: traceId,
                    ...(workspace === undefined ? {} : { [WORKSPACE_META]: workspace }) } }, {
                ...(signal === undefined ? {} : { signal }),
                ...(tool === undefined ? {} : { toolDefinition: tool }),
                timeout: config.toolCallTimeoutMs,
            });
            if (logSuccess || result.isError) {
                logger.emit({ ...context, phase: 'command.end', duration_ms: performance.now() - started,
                    result: result.isError ? 'error' : 'ok', ...(result.isError ? { error_code: 'tool_error' } : {}) });
            }
            if (query && logger.diagnostics) {
                logger.emit({ ...context, phase: 'query.summary', content_count: result.content?.length ?? 0,
                    result: result.isError ? 'error' : 'ok' });
            }
            // A failed call keeps the previous owner; seat-aware servers route events themselves.
            if (name === 'connect_seat' && !result.isError)
                onSeatBound(agent);
            return result;
        }
        catch (error) {
            const cancelled = signal?.aborted === true;
            logger.emit({ ...context, phase: 'command.end', duration_ms: performance.now() - started,
                result: cancelled ? 'cancelled' : 'error',
                error_code: cancelled ? 'cancelled' : 'tool_failed' });
            // An urgent event cancels the turn mid-call; report that plainly instead
            // of rethrowing the SDK's stringified object reason.
            if (cancelled)
                throw new Error(cancelledMessage(signal));
            throw error;
        }
    };
    return {
        instructions,
        get tools() { return tools; },
        onToolsChanged(listener) {
            toolListeners.add(listener);
            return () => { toolListeners.delete(listener); };
        },
        refreshTools,
        diagnose: () => ({ stderrTail: tail.snapshot() }),
        async call(name, args, agent, signal) {
            // The server routes by caller, so the session identity travels out of
            // band in `_meta`; it must never be a model-settable argument.
            return invoke(agent === undefined ? '' : String(agent.session.id), agent, name, args, signal, agent === undefined ? undefined : workspaceOf(ctx, agent));
        },
        async callAs(caller, name, args) {
            // Released sessions have no Agent left, so only their identity remains.
            return invoke(caller, undefined, name, args, undefined, undefined);
        },
        async dispose() {
            if (closed)
                return;
            closed = true;
            toolListeners.clear();
            await client.close();
        },
    };
}
