/**
 * Delivery policy for server events: buffer them, merge repeats, and hand the
 * batch to the game agent at the moment it can accept model-facing context.
 *
 * Events belong to the session that connected the game, not to a configured
 * id: whoever calls `connect_game` becomes the owner. While no owner exists the
 * queue simply holds, and a new owner starts from an empty queue because facts
 * from before the connection are stale.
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
    if (typeof candidate.notice !== 'string' || candidate.notice === '')
        return undefined;
    const envelope = {
        notice: candidate.notice,
        ...(typeof candidate.frame === 'number' ? { frame: candidate.frame } : {}),
        ...(typeof candidate.urgent === 'boolean' ? { urgent: candidate.urgent } : {}),
        ...(candidate.data === undefined ? {} : { data: candidate.data }),
    };
    return envelope;
}
export function createBridge(ctx, config) {
    const queue = [];
    let owner;
    const target = () => {
        const explicit = config.targetSession.trim();
        if (explicit !== '')
            return ctx.agents.get(SessionId(explicit));
        return owner;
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
            events: entries.map(entry => entry.notice),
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
    // A new owner starts clean: anything queued before the connection describes a
    // match this session has not observed, and stale notices mislead.
    const setOwner = (agent) => {
        owner = agent ?? undefined;
        if (queue.length !== 0) {
            const dropped = queue.reduce((total, item) => total + item.count, 0);
            queue.length = 0;
            ctx.logger.info(`dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} event(s) `
                + 'queued before connect_game');
        }
    };
    const notify = (params) => {
        const envelope = readEnvelope(params);
        if (envelope === undefined)
            return;
        const agent = target();
        const entry = { notice: envelope.notice, count: 1, samples: [envelope] };
        // Urgent news is the only thing allowed to cut a running turn short.
        if (agent !== undefined && envelope.urgent === true) {
            void flushNow(agent, true, entry);
            return;
        }
        // An idle owner has nothing to interrupt, so a queued batch would wait for
        // a turn that may never start. Wake it once with whatever has accumulated.
        if (agent !== undefined && agent.status === 'idle') {
            queue.push(entry);
            void flushNow(agent, false);
            return;
        }
        const existing = queue.find(item => item.notice === envelope.notice);
        if (existing === undefined) {
            queue.push(entry);
            if (queue.length > config.maxPending)
                queue.shift();
        }
        else {
            existing.count += 1;
            if (existing.samples.length < MAX_SAMPLES)
                existing.samples.push(envelope);
        }
    };
    return { notify, setOwner };
}
