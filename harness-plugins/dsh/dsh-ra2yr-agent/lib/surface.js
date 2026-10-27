/**
 * Narrow what a battle Agent can see: its inherited tools and its system prompt.
 *
 * The preset that composes this server decides which tools EXIST and which
 * persona text the Agent carries; this row decides what reaches that Agent's
 * requests. Two registries are narrowed separately because they are separate:
 * `ctx.tools.restrict()` filters the tool layer, while prompt sections are
 * contributed by their own rows and are filtered in the assembly waterfall.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only tool trigger: a rebind announces `agent-preset/selected`,
 * and `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent/surface
 */
import z from '@deepseek-ai/schemastery';
import { SurfacePolicy } from "./policy.js";
import { DEFAULT_KEPT_SECTIONS, selectSections } from "./sections.js";
/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-surface';
/** Services the narrowing is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents'];
/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
    presetId: z.string().default('ra2yr'),
    toolPrefix: z.string().default('mcp__ra2yr__'),
    keepSections: z.array(String).default([...DEFAULT_KEPT_SECTIONS]),
});
/**
 * Keep a preset's Agents on this server's tools and sections, and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity, surviving tool prefix and section names.
 */
export function apply(ctx, config) {
    const composed = (agent) => ctx.get('agentPresets')?.composedPreset(agent.ctx);
    const policy = new SurfacePolicy({
        composedPreset: composed,
        visibleToolNames: agent => ctx.tools.schemas(agent).map(tool => tool.name),
        liveAgents: () => ctx.agents.list(),
    }, config);
    ctx.on('agent/created', ({ agent }) => {
        policy.reconcile(agent);
        return undefined;
    });
    ctx.on('agent-preset/selected', () => {
        policy.reconcileAll();
        return undefined;
    });
    ctx.on('tools/change', () => {
        policy.reconcileAll();
        return undefined;
    });
    ctx.on('agent/disposed', ({ agent }) => {
        policy.forget(agent);
        return undefined;
    });
    ctx.effect(() => () => { policy.dispose(); }, 'ra2yr-surface.masks');
    // Sections are registered by the plugins that own them, so a battle turn
    // narrows them here; the tool mask above cannot reach this registry.
    ctx.on('system-prompt/assemble', async (_assembly, context, next) => {
        const agent = context.agent;
        if (agent === undefined || composed(agent) !== config.presetId)
            return next();
        const upstream = await next();
        return { ...upstream, sections: selectSections(upstream.sections, config.keepSections) };
    });
}
