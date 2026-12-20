/**
 * Delivery policy for server events: buffer them, merge repeats, and hand the
 * batch to the game agent at the moment it can accept model-facing context.
 *
 * Targeted events belong to the current seat holder and carry a match id, so
 * transfers and directory reuse cannot inherit stale queues. Untargeted legacy
 * events fall back to the configured session or the session that bound a seat;
 * they wait in a queue when no suitable live Agent exists.
 *
 * @module
 */
import { createUserMessage } from '@deepseek-ai/dsh-llm';
import { SessionId } from '@deepseek-ai/dsh-session';
import { deliverToSettled as handoff } from './handoff.js';
import { PendingQueue, deliversImmediately } from './pending.js';
import { readEnvelope } from './notice.js';
import { advanceRoute } from './route-state.js';
export function createBridge(ctx, config) {
    const pending = new PendingQueue(config.maxPending);
    // The bound session id, not its Agent: a disposed Agent must not receive
    // later batches. Delivery resolves the live Agent for this id each time.
    let ownerId;
    // One queue per targeted session: a seat's events belong to its holder, and a
    // seat transfer must not leak the previous holder's backlog into the new one.
    const channels = new Map();
    // A settled subagent's Agent is torn down; only its session survives. Remember
    // who its parent is, so a later notice can be delivered by cold resume.
    const parents = new Map();
    ctx.on('agent/created', ({ agent }) => {
        const parent = agent.session.header.parentSession;
        if (parent !== undefined)
            parents.set(String(agent.session.id), String(parent));
    });
    const channel = (id) => {
        let found = channels.get(id);
        if (found === undefined) {
            found = { queue: new PendingQueue(config.maxPending),
                route: { match: undefined, ended: false } };
            channels.set(id, found);
        }
        return found;
    };
    const agentFor = (id) => ctx.agents.get(SessionId(id));
    const target = () => {
        const explicit = config.targetSession.trim();
        if (explicit !== '')
            return ctx.agents.get(SessionId(explicit));
        return ownerId === undefined ? undefined : ctx.agents.get(SessionId(ownerId));
    };
    const render = (entries) => `[${config.serverName}] ${String(entries.length)} 类事件\n${JSON.stringify(entries)}`;
    /** Deliver through the subagent service when a settled child is targeted. */
    const deliverToSettled = async (to, entries) => {
        const parentId = parents.get(to);
        return handoff({
            parentOf: () => (parentId === undefined ? undefined : ctx.agents.get(SessionId(parentId))),
            sender: () => {
                const service = ctx.get('subagents');
                if (service?.sendMessage === undefined)
                    return undefined;
                return (parent, target, text, signal) => service.sendMessage(parent, SessionId(target), [{ type: 'text', text }], { signal });
            },
            warn: message => { ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): ${message}`); },
        }, to, render(entries));
    };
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
    const flushQueue = async (agent, queue, urgent, extra) => {
        const entries = extra === undefined ? queue.drain() : [...queue.drain(), extra];
        try {
            await deliver(agent, entries, urgent);
        }
        catch (error) {
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): delivery failed: ${String(error)}`);
        }
    };
    // A running agent gets its queue at its next step boundary; this is the only
    // place a non-urgent batch enters model context.
    ctx.on('agent/pre-step', async (payload, next) => {
        const decision = await next();
        const agent = payload.agent;
        if (decision.kind !== 'enter')
            return decision;
        const routed = channels.get(String(agent.session.id));
        const queue = routed?.queue ?? pending;
        if (queue.size === 0)
            return decision;
        if (routed === undefined && agent !== target())
            return decision;
        return { ...decision, messages: [...decision.messages, message(queue.drain(), false)] };
    });
    // A new binding starts clean: anything queued before connect_seat describes a
    // match this session has not observed, and stale notices mislead.
    const setOwner = (agent) => {
        const bound = agent ?? undefined;
        ownerId = bound === undefined ? undefined : String(bound.session.id);
        const routed = ownerId === undefined ? undefined : channels.get(ownerId);
        if (routed !== undefined && routed.queue.size !== 0) {
            const dropped = routed.queue.count;
            routed.queue.drain();
            ctx.logger.info(`dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} event(s) `
                + 'queued before connect_seat');
        }
        if (pending.size !== 0) {
            const dropped = pending.count;
            pending.drain();
            ctx.logger.info(`dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} event(s) `
                + 'queued before connect_seat');
        }
    };
    const notify = (params) => {
        const envelope = readEnvelope(params);
        if (envelope === undefined)
            return;
        const entry = { notice: envelope.notice, count: 1, samples: [envelope] };
        const urgent = envelope.urgent === true;
        if (envelope.target !== undefined) {
            const routed = channel(envelope.target);
            const decision = advanceRoute(routed.route, envelope);
            if (!decision.accepted)
                return;
            if (decision.reset) {
                const dropped = routed.queue.count;
                routed.queue.drain();
                if (dropped !== 0) {
                    ctx.logger.info(`dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} stale event(s) `
                        + 'after a match or seat transfer');
                }
            }
            const agent = agentFor(envelope.target);
            if (agent === undefined) {
                // The holder may be a settled subagent: resume it instead of queueing a
                // message only a live Agent could ever drain.
                void deliverToSettled(envelope.target, [entry]).then((delivered) => {
                    if (delivered)
                        return;
                    routed.queue.push(entry);
                    ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): no live session holds `
                        + 'that seat; the event waits for it to run again');
                });
                return;
            }
            if (deliversImmediately(urgent, agent.status, routed.queue.size, config.maxPending)) {
                routed.queue.push(entry);
                void flushQueue(agent, routed.queue, urgent);
                return;
            }
            const outcome = routed.queue.push(entry);
            if (outcome !== 'overflow')
                return;
            if (agent !== undefined) {
                void flushQueue(agent, routed.queue, false);
                return;
            }
            const dropped = routed.queue.dropOldest();
            ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): no session holds seat `
                + `${String(dropped?.count ?? 0)} event(s) dropped`);
            return;
        }
        const agent = target();
        // Urgent news cuts the turn, an idle target must be woken, and a full queue
        // is the documented moment to deliver instead of dropping.
        if (agent !== undefined
            && deliversImmediately(urgent, agent.status, pending.size, config.maxPending)) {
            pending.push(entry);
            void flushQueue(agent, pending, urgent);
            return;
        }
        const outcome = pending.push(entry);
        if (outcome !== 'overflow')
            return;
        if (agent !== undefined) {
            void flushQueue(agent, pending, false);
            return;
        }
        // No target session exists, so there is nobody to deliver to; keep the
        // newest notices and report the loss instead of hiding it.
        const dropped = pending.dropOldest();
        ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): no target session; dropped `
            + `${String(dropped?.count ?? 0)} queued event(s)`);
    };
    // A turn can end without another step, so the pre-step hook alone would strand
    // a tail of notices until the user speaks again. Flush once on the transition.
    ctx.on('agent/status', ({ agent, status }) => {
        if (status !== 'idle')
            return;
        const routed = channels.get(String(agent.session.id));
        const queue = routed?.queue ?? pending;
        if (queue.size === 0)
            return;
        if (routed === undefined && agent !== target())
            return;
        void flushQueue(agent, queue, false);
    });
    return { notify, setOwner };
}
