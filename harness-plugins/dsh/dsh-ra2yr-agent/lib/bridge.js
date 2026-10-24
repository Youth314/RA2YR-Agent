/**
 * Delivery policy for server events: buffer them, merge repeats, and hand the
 * batch to the game agent at the moment it can accept model-facing context.
 *
 * Only non-interrupt events are ever queued; everything else is delivered on
 * arrival. A queue that reaches the cap is delivered immediately, because a
 * long tool call may leave no step boundary to flush at.
 *
 * @module
 */
import { createUserMessage } from '@deepseek-ai/dsh-llm';
import { SessionId } from '@deepseek-ai/dsh-session';
/** How many payload samples one merged entry keeps. */
const MAX_SAMPLES = 8;
/** Narrow an untrusted notification payload to an envelope. */
export function readEnvelope(params) {
    const data = params?.data;
    if (typeof data !== 'object' || data === null)
        return undefined;
    const candidate = data;
    if (typeof candidate.event !== 'string' || candidate.event === '')
        return undefined;
    const envelope = {
        event: candidate.event,
        ...(typeof candidate.frame === 'number' ? { frame: candidate.frame } : {}),
        ...(typeof candidate.interrupt === 'boolean' ? { interrupt: candidate.interrupt } : {}),
        ...(candidate.data === undefined ? {} : { data: candidate.data }),
    };
    return envelope;
}
/**
 * Install the delivery policy.
 * @param ctx - plugin context carrying agents, sessions and the tool registry.
 * @param config - server namespace and queue limits.
 * @returns a handler that accepts one notification payload.
 */
export function createBridge(ctx, config) {
    const queue = [];
    const prefix = `mcp__${config.serverName}__`;
    const target = () => {
        const explicit = config.targetSession.trim();
        if (explicit !== '')
            return ctx.agents.get(SessionId(explicit));
        const mounted = ctx.agents.roots().filter(agent => ctx.tools.schemas(agent).some(tool => tool.name.startsWith(prefix)));
        if (mounted.length === 1)
            return mounted[0];
        const idle = mounted.filter(agent => agent.status === 'idle');
        return idle.length === 1 ? idle[0] : undefined;
    };
    const drain = () => {
        const entries = queue.slice();
        queue.length = 0;
        return entries;
    };
    const render = (entries) => `[${config.serverName}] ${String(entries.length)} 类事件\n${JSON.stringify(entries)}`;
    const message = (entries, urgent) => createUserMessage({
        content: [{ type: 'text', text: render(entries) }],
        source: {
            kind: 'ra2yr-mcp-event',
            events: entries.map(entry => entry.event),
            count: entries.reduce((total, entry) => total + entry.count, 0),
            urgent,
        },
    });
    const deliver = async (agent, entries, urgent) => {
        if (entries.length === 0)
            return;
        const item = message(entries, urgent);
        if (urgent)
            agent.cancel({ kind: 'user' }, { keepInbox: true });
        if (urgent || agent.status === 'idle')
            agent.followup(item);
        else
            agent.steer(item);
        await ctx.sessions.flush(agent.session);
    };
    const flushNow = async (agent, urgent, extra) => {
        const entries = extra === undefined ? drain() : [...drain(), extra];
        try {
            await deliver(agent, entries, urgent);
        }
        catch (error) {
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): delivery failed: ${String(error)}`);
        }
    };
    // A running agent gets the queue at its next step boundary; this is the only
    // place a non-urgent batch enters model context.
    ctx.on('agent/pre-step', async (payload, next) => {
        const decision = await next();
        const agent = payload.agent;
        if (queue.length === 0 || decision.kind !== 'enter')
            return decision;
        if (agent !== target())
            return decision;
        const events = drain();
        return { kind: 'enter', messages: [...decision.messages, message(events, false)] };
    });
    /**
     * Retry a queued batch when no target could be resolved yet.
     *
     * Events can arrive while the plugin is activating, before any Session has
     * this server's tools. Without this, such a batch waits for an unrelated
     * turn or a status change that may never come.
     */
    let retry;
    let retries = 0;
    const RETRY_DELAY_MS = 1_000;
    const MAX_RETRIES = 30;
    const scheduleFlush = () => {
        if (retry !== undefined)
            return;
        if (retries >= MAX_RETRIES) {
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): ${String(queue.length)} queued event(s) `
                + 'have no target session; set targetSession to deliver them');
            return;
        }
        retry = setTimeout(() => {
            retry = undefined;
            retries += 1;
            const agent = target();
            if (agent === undefined || queue.length === 0) {
                scheduleFlush();
                return;
            }
            retries = 0;
            void flushNow(agent, false);
        }, RETRY_DELAY_MS);
    };
    ctx.effect(() => () => {
        if (retry !== undefined)
            clearTimeout(retry);
        retry = undefined;
    }, 'ra2yr-agent.retry');
    // Idle is the other delivery point: a queued batch would otherwise wait for a
    // turn that may never start.
    ctx.on('agent/status', (payload) => {
        if (payload.status !== 'idle' || queue.length === 0)
            return;
        if (payload.agent !== target())
            return;
        retries = 0;
        void flushNow(payload.agent, false);
    });
    return (params) => {
        const envelope = readEnvelope(params);
        if (envelope === undefined)
            return;
        const agent = target();
        const entry = { event: envelope.event, count: 1, samples: [envelope] };
        // An idle agent starts a fresh turn: nothing to interrupt.
        if (agent !== undefined && agent.status === 'idle') {
            retries = 0;
            void flushNow(agent, false, entry);
            return;
        }
        // An active turn is only cut short when asked, or when the queue would
        // otherwise keep growing behind a long tool call.
        if (agent !== undefined && (envelope.interrupt === true
            || queue.length + 1 >= config.maxPending)) {
            void flushNow(agent, true, entry);
            return;
        }
        const existing = queue.find(item => item.event === envelope.event);
        if (existing === undefined) {
            queue.push(entry);
        }
        else {
            existing.count += 1;
            if (existing.samples.length < MAX_SAMPLES)
                existing.samples.push(envelope);
        }
        if (agent === undefined)
            scheduleFlush();
    };
}
