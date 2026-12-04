/**
 * Preset half of the bundle: publish the tools one preset may see.
 *
 * Every preset mounts this row and shares the profile's single connection. The
 * row decides the tool face: `tools` empty publishes everything, a list
 * publishes only those names, which is how a host preset offers lifecycle
 * operations without offering unit orders.
 *
 * @module dsh-ra2yr-agent/tools
 */
import { createMcpToolDefinition } from '@deepseek-ai/dsh-mcp-client';
import { Config as ConfigSchema } from "./config.js";
import { selectTools } from "./tool-selection.js";
/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-tools';
/** The connection comes from the profile-root row. */
export const inject = ['tools', 'systemPrompt', 'ra2yrConnection'];
/** Model-facing name for one upstream tool. */
export function publicName(serverName, rawName) {
    return `mcp__${serverName}__${rawName}`;
}
/**
 * Register this preset's share of the server's tools.
 * @param ctx - preset-scope context carrying tools and the prompt.
 * @param config - server namespace and optional tool allow list.
 */
export async function apply(ctx, config) {
    const connection = ctx.ra2yrConnection;
    try {
        await connection.whenReady();
    }
    catch (error) {
        if (config.failOnStartupError)
            throw error;
        ctx.logger.error(`dsh-ra2yr-agent(${config.serverName}): no game tools published: ${String(error)}`);
        return;
    }
    let published = {
        definitions: [], disposers: [],
    };
    let stopped = false;
    const disposePublished = () => {
        for (const dispose of published.disposers)
            dispose();
        published = { definitions: [], disposers: [] };
    };
    /** Publish the current list; called once at start and on every refresh. */
    const publish = () => {
        if (stopped)
            return;
        const available = connection.tools();
        const wanted = selectTools(available, config.tools, config.includeExtensions);
        const definitions = wanted.map(tool => createMcpToolDefinition(ctx, {
            name: publicName(config.serverName, tool.name),
            rawName: tool.name,
            description: tool.description ?? '',
            inputSchema: tool.inputSchema,
            outputSchema: tool.outputSchema,
            taskRequired: tool.execution?.taskSupport === 'required',
            call: (args, execution) => connection.call(tool.name, args, execution.agent, execution.signal),
        }));
        // The registry rejects a duplicate name, so the previous generation must be
        // gone before the replacement is inserted. Keep its definitions so a failed
        // registration can put the old face back instead of leaving zero tools.
        const previous = published;
        for (const dispose of previous.disposers)
            dispose();
        published = { definitions, disposers: [] };
        try {
            published.disposers = definitions.map(definition => ctx.tools.register(definition));
        }
        catch (error) {
            for (const dispose of published.disposers)
                dispose();
            published = { definitions: [], disposers: [] };
            try {
                published = {
                    definitions: previous.definitions,
                    disposers: previous.definitions.map(definition => ctx.tools.register(definition)),
                };
            }
            catch (restoreError) {
                ctx.logger.error(`dsh-ra2yr-agent(${config.serverName}): tool refresh failed and the previous ` +
                    `generation could not be restored: ${String(restoreError)}`);
            }
            ctx.logger.error(`dsh-ra2yr-agent(${config.serverName}): tool registration failed: ${String(error)}`);
        }
    };
    for (const missing of config.tools.filter(name => !connection.tools().some(tool => tool.name === name))) {
        ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): no such tool ${missing}`);
    }
    publish();
    let stopListening = () => { };
    try {
        stopListening = connection.onToolsChanged(() => { publish(); });
    }
    catch (error) {
        ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): tool refresh unavailable: ${String(error)}`);
    }
    ctx.effect(() => () => {
        stopped = true;
        stopListening();
        disposePublished();
    }, 'ra2yr-tools.registry');
    // Server instructions belong in the system prompt, as the stock bridge does.
    ctx.effect(() => ctx.systemPrompt.section({
        name: `mcp:${config.serverName}`,
        order: ctx.systemPrompt.getSectionOrder('MCP_SERVERS'),
        interpolate: false,
        text: () => connection.instructions(),
    }), 'ra2yr-tools.prompt');
}
export { ConfigSchema as Config };
