/**
 * Narrow a battle Agent's inherited tool set to this server's own tools.
 *
 * The preset that composes this server decides which tools EXIST; this row
 * decides which inherited tools one of its Agents keeps. `ctx.tools.restrict()`
 * is the registry's own per-scope filter: masked tools leave the prompt, the
 * lookup and the dispatch table, so they become indistinguishable from tools
 * that were never registered.
 *
 * A blank Session may exist before its preset is chosen, so Agent creation
 * cannot be the only trigger: a rebind announces `agent-preset/selected`, and
 * `tools/change` covers this server's tools arriving after the Agent exists.
 *
 * @module dsh-ra2yr-agent/surface
 */
import z from '@deepseek-ai/schemastery';
import { SurfacePolicy } from "./policy.js";
/** Cordis plugin name used by loader diagnostics. */
export const name = 'ra2yr-surface';
/** Services the mask is built from; the preset registry is read lazily. */
export const inject = ['tools', 'agents'];
/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
    presetId: z.string().default('ra2yr'),
    toolPrefix: z.string().default('mcp__ra2yr__'),
});
/**
 * Keep a preset's Agents on this server's tools and nothing else.
 * @param ctx - profile-root plugin context owning the listeners and masks.
 * @param config - preset identity and the tool-name prefix that survives.
 */
export function apply(ctx, config) {
    const policy = new SurfacePolicy({
        composedPreset: agent => ctx.get('agentPresets')?.composedPreset(agent.ctx),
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
}
