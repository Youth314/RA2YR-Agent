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

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import type { ContextFormed } from '@deepseek-ai/dsh-llm'
import { SessionId } from '@deepseek-ai/dsh-session'
import type { UserMessage } from '@deepseek-ai/dsh-llm'
import { deliverToSettled as handoff } from './handoff.js'
import { PendingQueue, deliversImmediately } from './pending.js'
import { readEnvelope } from './notice.js'
import type { NoticeEnvelope } from './notice.js'

export type { NoticeEnvelope } from './notice.js'

declare module '@deepseek-ai/dsh-llm' {
  interface MessageSourceMap {
    /** Model input formed from one or more MCP server events. */
    'ra2yr-mcp-event': {
      readonly kind: 'ra2yr-mcp-event'
      /** Event names represented by this message. */
      readonly events: readonly string[]
      /** Number of raw events merged into this message. */
      readonly count: number
      /** Whether the batch interrupted an active turn. */
      readonly urgent: boolean
    } & ContextFormed
  }
}

/** Queued notices merged under one name. */
export interface QueueEntry {
  readonly notice: string
  /** How many notices were merged under this name. */
  count: number
  /** Bounded payload samples, oldest first. */
  readonly samples: NoticeEnvelope[]
}

/** Delivery settings fixed at plugin load. */
export interface BridgeConfig {
  /** MCP server name; events arriving for another server are ignored. */
  readonly serverName: string
  /** Cap on queued events. */
  readonly maxPending: number
  /** Session identity that always wins; empty discovers from mounted tools. */
  readonly targetSession: string
}

/**
 * Install the delivery policy.
 * @param ctx - plugin context carrying agents, sessions and the tool registry.
 * @param config - server namespace and queue limits.
 * @returns a handler that accepts one notification payload.
 */
/** Delivery face of the bridge: the notification sink plus the owner binding. */
export interface Bridge {
  /** Accept one `notifications/message` payload. */
  notify(params: unknown): void
  /** Bind the session that just connected the game; drops any backlog. */
  setOwner(agent: unknown): void
}

export function createBridge(ctx: Context, config: BridgeConfig): Bridge {
  const pending = new PendingQueue(config.maxPending)
  let owner: Agent | undefined
  // One queue per targeted session: a seat's events belong to its holder, and a
  // seat transfer must not leak the previous holder's backlog into the new one.
  const channels = new Map<string, { queue: PendingQueue, epoch: number }>()
  // A settled subagent's Agent is torn down; only its session survives. Remember
  // who its parent is, so a later notice can be delivered by cold resume.
  const parents = new Map<string, string>()
  ctx.on('agent/created', ({ agent }) => {
    const parent = agent.session.header.parentSession
    if (parent !== undefined) parents.set(String(agent.session.id), String(parent))
  })

  const channel = (id: string): { queue: PendingQueue, epoch: number } => {
    let found = channels.get(id)
    if (found === undefined) {
      found = { queue: new PendingQueue(config.maxPending), epoch: -1 }
      channels.set(id, found)
    }
    return found
  }

  const agentFor = (id: string): Agent | undefined =>
    ctx.agents.list().find(candidate => String(candidate.session.id) === id)

  const target = (): Agent | undefined => {
    const explicit = config.targetSession.trim()
    if (explicit !== '') return ctx.agents.get(SessionId(explicit))
    return owner
  }

  const render = (entries: readonly QueueEntry[]): string => {
    // A peer message is one sentence, not a payload to parse.
    const spoken = entries.map((entry) => {
      const sample = entry.samples[0]
      const data = sample?.data
      if (typeof data !== 'object' || data === null) return undefined
      const text = (data as { text?: unknown }).text
      if (typeof text !== 'string' || text === '') return undefined
      const from = entry.notice === 'seat_report'
        ? `${String((data as { name?: unknown }).name ?? '玩家')} 的汇报`
        : '主持消息'
      return `[${config.serverName}] ${from}：${text}`
    })
    if (spoken.length === entries.length && spoken.every(line => line !== undefined)) {
      return spoken.join('\n')
    }
    return `[${config.serverName}] ${String(entries.length)} 类事件\n${JSON.stringify(entries)}`
  }

  /** Deliver through the subagent service when a settled child is targeted. */
  const deliverToSettled = async (to: string, entries: readonly QueueEntry[]): Promise<boolean> => {
    const parentId = parents.get(to)
    return handoff({
      parentOf: () => (parentId === undefined ? undefined : ctx.agents.get(SessionId(parentId))),
      sender: () => {
        const service = ctx.get('subagents') as
          { sendMessage?: (parent: Agent, id: SessionId, content: { type: 'text', text: string }[],
            options: { signal: AbortSignal }) => Promise<unknown> } | undefined
        if (service?.sendMessage === undefined) return undefined
        return (parent, target, text, signal) => service.sendMessage!(
          parent as Agent, SessionId(target), [{ type: 'text', text }], { signal })
      },
      warn: message => { ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): ${message}`) },
    }, to, render(entries))
  }

  const message = (entries: readonly QueueEntry[], urgent: boolean): UserMessage =>
    createUserMessage({
      content: [{ type: 'text', text: render(entries) }],
      source: {
        kind: 'ra2yr-mcp-event',
        events: entries.map(entry => entry.notice),
        count: entries.reduce((total, entry) => total + entry.count, 0),
        urgent,
      },
    })

  const deliver = async (agent: Agent, entries: readonly QueueEntry[], urgent: boolean): Promise<void> => {
    if (entries.length === 0) return
    const item = message(entries, urgent)
    if (urgent) agent.cancel({ kind: 'user' }, { keepInbox: true })
    if (urgent || agent.status === 'idle') agent.followup(item)
    else agent.steer(item)
    await ctx.sessions.flush(agent.session)
  }

  const flushQueue = async (agent: Agent, queue: PendingQueue, urgent: boolean,
                            extra?: QueueEntry): Promise<void> => {
    const entries = extra === undefined ? queue.drain() : [...queue.drain(), extra]
    try {
      await deliver(agent, entries, urgent)
    } catch (error: unknown) {
      ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): delivery failed: ${String(error)}`)
    }
  }

  // A running agent gets its queue at its next step boundary; this is the only
  // place a non-urgent batch enters model context.
  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next()
    const agent = payload.agent
    if (decision.kind !== 'enter') return decision
    const routed = channels.get(String(agent.session.id))
    const queue = routed?.queue ?? pending
    if (queue.size === 0) return decision
    if (routed === undefined && agent !== target()) return decision
    return { kind: 'enter', messages: [...decision.messages, message(queue.drain(), false)] }
  })

  // A new owner starts clean: anything queued before the connection describes a
  // match this session has not observed, and stale notices mislead.
  const setOwner = (agent: unknown): void => {
    owner = (agent as Agent | undefined) ?? undefined
    const routed = owner === undefined ? undefined : channels.get(String(owner.session.id))
    if (routed !== undefined && routed.queue.size !== 0) {
      const dropped = routed.queue.count
      routed.queue.drain()
      ctx.logger.info(
        `dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} event(s) `
        + 'queued before connect_game')
    }
    if (pending.size !== 0) {
      const dropped = pending.count
      pending.drain()
      ctx.logger.info(
        `dsh-ra2yr-agent(${config.serverName}): dropped ${String(dropped)} event(s) `
        + 'queued before connect_game')
    }
  }

  const notify = (params: unknown): void => {
    const envelope = readEnvelope(params)
    if (envelope === undefined) return
    const entry: QueueEntry = { notice: envelope.notice, count: 1, samples: [envelope] }
    const urgent = envelope.urgent === true
    if (envelope.target !== undefined) {
      const routed = channel(envelope.target)
      // A notice produced by an older holder must not reach the current one.
      if (envelope.epoch !== undefined) {
        if (envelope.epoch < routed.epoch) return
        routed.epoch = envelope.epoch
      }
      const agent = agentFor(envelope.target)
      if (agent === undefined) {
        // The holder may be a settled subagent: resume it instead of queueing a
        // message only a live Agent could ever drain.
        void deliverToSettled(envelope.target, [entry]).then((delivered) => {
          if (delivered) return
          routed.queue.push(entry)
          ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): no live session holds `
            + 'that seat; the event waits for it to run again')
        })
        return
      }
      if (deliversImmediately(urgent, agent.status, routed.queue.size, config.maxPending)) {
        routed.queue.push(entry)
        void flushQueue(agent, routed.queue, urgent)
        return
      }
      const outcome = routed.queue.push(entry)
      if (outcome !== 'overflow') return
      if (agent !== undefined) {
        void flushQueue(agent, routed.queue, false)
        return
      }
      const dropped = routed.queue.dropOldest()
      ctx.logger.warn(
        `dsh-ra2yr-agent(${config.serverName}): no session holds seat `
        + `${String(dropped?.count ?? 0)} event(s) dropped`)
      return
    }
    const agent = target()
    // Urgent news cuts the turn, an idle target must be woken, and a full queue
    // is the documented moment to deliver instead of dropping.
    if (agent !== undefined
        && deliversImmediately(urgent, agent.status, pending.size, config.maxPending)) {
      pending.push(entry)
      void flushQueue(agent, pending, urgent)
      return
    }
    const outcome = pending.push(entry)
    if (outcome !== 'overflow') return
    if (agent !== undefined) {
      void flushQueue(agent, pending, false)
      return
    }
    // No target session exists, so there is nobody to deliver to; keep the
    // newest notices and report the loss instead of hiding it.
    const dropped = pending.dropOldest()
    ctx.logger.warn(
      `dsh-ra2yr-agent(${config.serverName}): no target session; dropped `
      + `${String(dropped?.count ?? 0)} queued event(s)`)
  }

  // A turn can end without another step, so the pre-step hook alone would strand
  // a tail of notices until the user speaks again. Flush once on the transition.
  ctx.on('agent/status', ({ agent, status }) => {
    if (status !== 'idle') return
    const routed = channels.get(String(agent.session.id))
    const queue = routed?.queue ?? pending
    if (queue.size === 0) return
    if (routed === undefined && agent !== target()) return
    void flushQueue(agent, queue, false)
  })

  return { notify, setOwner }
}
