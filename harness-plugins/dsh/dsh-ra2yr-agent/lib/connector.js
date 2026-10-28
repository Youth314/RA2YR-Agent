/**
 * MCP connection for one server, with server notifications surfaced.
 *
 * The stock bridge keeps its SDK client private and drops
 * `notifications/message`, so this module opens its own connection. It only
 * depends on the package's public tool-definition helper and the MCP SDK, so
 * the built output never imports another package's TypeScript sources.
 *
 * @module
 */
import { createMcpToolDefinition } from '@deepseek-ai/dsh-mcp-client';
import { scrubbedParentEnv } from '@deepseek-ai/dsh-subprocess';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { LoggingMessageNotificationParamsSchema } from '@modelcontextprotocol/core';
/** Build the transport selected by config. */
function createTransport(config) {
    if (config.transport === 'streamable-http') {
        return new StreamableHTTPClientTransport(new URL(config.url), {
            requestInit: { headers: config.headers },
        });
    }
    return new StdioClientTransport({
        command: config.command,
        args: config.args,
        cwd: config.cwd,
        env: { ...scrubbedParentEnv(), ...config.env },
    });
}
/** Metadata key the server reads the calling session from. */
const CLIENT_META = 'ra2yr/client';
/** Model-facing name for one upstream tool. */
function publicName(serverName, rawName) {
    return `mcp__${serverName}__${rawName}`;
}
/** Register every listed tool and return their disposers. */
async function registerTools(client, ctx, config, onConnectGame) {
    const disposers = new Map();
    if (client.getServerCapabilities()?.tools === undefined)
        return disposers;
    const response = await client.listTools(undefined, { cacheMode: 'refresh' });
    const definitions = response.tools.map((tool) => [
        publicName(config.serverName, tool.name),
        createMcpToolDefinition(ctx, {
            name: publicName(config.serverName, tool.name),
            rawName: tool.name,
            description: tool.description ?? '',
            inputSchema: tool.inputSchema,
            outputSchema: tool.outputSchema,
            taskRequired: tool.execution?.taskSupport === 'required',
            call: async (args, execution) => {
                // The server routes by caller, so the session identity travels out of
                // band in `_meta`; it must never be a model-settable argument.
                const caller = execution.agent === undefined
                    ? ''
                    : String(execution.agent.session.id);
                const result = await client.callTool({ name: tool.name, arguments: args, _meta: { [CLIENT_META]: caller } }, { signal: execution.signal, timeout: config.toolCallTimeoutMs, toolDefinition: tool });
                // Whoever connects owns this connection's events; a failed call keeps
                // the previous owner.
                if (tool.name === 'connect_game' && !result.isError)
                    onConnectGame(execution.agent);
                return result;
            },
        }),
    ]);
    try {
        for (const [name, definition] of definitions) {
            disposers.set(name, ctx.tools.register(definition));
        }
    }
    catch (error) {
        for (const dispose of disposers.values())
            dispose();
        disposers.clear();
        ctx.logger.error(`dsh-ra2yr-agent(${config.serverName}): tool registration failed: ${String(error)}`);
        throw error;
    }
    return disposers;
}
/**
 * Connect once and publish the server's tools on `ctx.tools`.
 *
 * `notifications/message` params go straight to `onEvent`; a throwing handler
 * is logged instead of breaking the transport.
 * @param ctx - plugin context owning the tool registrations.
 * @param config - resolved server and policy config.
 * @param onEvent - receiver for each notification's params.
 * @returns the live connection handle.
 */
export async function connect(ctx, config, onEvent, onConnectGame = () => { }) {
    const client = new Client({ name: 'dsh-ra2yr-agent', version: '0.1.0' }, { capabilities: {} });
    client.setNotificationHandler('notifications/message', { params: LoggingMessageNotificationParamsSchema }, (params) => {
        try {
            onEvent(params);
        }
        catch (error) {
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): event handler failed: ${String(error)}`);
        }
    });
    await client.connect(createTransport(config));
    const disposers = await registerTools(client, ctx, config, onConnectGame);
    const serverText = client.getInstructions()?.trimEnd() ?? '';
    const instructions = serverText === ''
        ? ''
        : `### MCP server: ${config.serverName}\n\n${serverText}`;
    let closed = false;
    return {
        instructions: () => instructions,
        async dispose() {
            if (closed)
                return;
            closed = true;
            for (const dispose of disposers.values())
                dispose();
            disposers.clear();
            await client.close();
        },
    };
}
