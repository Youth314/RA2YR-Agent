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
import { PendingQueue } from './pending.js'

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

/** One notice as the server wrote it into the notification payload. */
export interface NoticeEnvelope {
  readonly notice: string
  readonly frame?: number
  readonly data?: unknown
  readonly urgent?: boolean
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

/** Narrow an untrusted notification payload to an envelope. */
export function readEnvelope(params: unknown): NoticeEnvelope | undefined {
  const data = (params as { data?: unknown } | null)?.data
  if (typeof data !== 'object' || data === null) return undefined
  const candidate = data as Record<string, unknown>
  if (typeof candidate.notice !== 'string' || candidate.notice === '') return undefined
  const envelope: NoticeEnvelope = {
    notice: candidate.notice,
    ...(typeof candidate.frame === 'number' ? { frame: candidate.frame } : {}),
    ...(typeof candidate.urgent === 'boolean' ? { urgent: candidate.urgent } : {}),
    ...(candidate.data === undefined ? {} : { data: candidate.data }),
  }
  return envelope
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

  const target = (): Agent | undefined => {
    const explicit = config.targetSession.trim()
    if (explicit !== '') return ctx.agents.get(SessionId(explicit))
    return owner
  }

  const drain = (): QueueEntry[] => pending.drain()

  const render = (entries: readonly QueueEntry[]): string =>
    `[${config.serverName}] ${String(entries.length)} 类事件\n${JSON.stringify(entries)}`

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

  const flushNow = async (agent: Agent, urgent: boolean, extra?: QueueEntry): Promise<void> => {
    const entries = extra === undefined ? drain() : [...drain(), extra]
    try {
      await deliver(agent, entries, urgent)
    } catch (error: unknown) {
      ctx.logger.warn(`dsh-ra2yr-agent(${config.serverName}): delivery failed: ${String(error)}`)
    }
  }

  // A running agent gets the queue at its next step boundary; this is the only
  // place a non-urgent batch enters model context.
  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next()
    const agent = payload.agent
    if (pending.size === 0 || decision.kind !== 'enter') return decision
    if (agent !== target()) return decision
    const events = drain()
    return { kind: 'enter', messages: [...decision.messages, message(events, false)] }
  })

  // A new owner starts clean: anything queued before the connection describes a
  // match this session has not observed, and stale notices mislead.
  const setOwner = (agent: unknown): void => {
    owner = (agent as Agent | undefined) ?? undefined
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
    const agent = target()
    const entry: QueueEntry = { notice: envelope.notice, count: 1, samples: [envelope] }
    // Urgent news is the only thing allowed to cut a running turn short.
    if (agent !== undefined && envelope.urgent === true) {
      void flushNow(agent, true, entry)
      return
    }
    // An idle owner has nothing to interrupt, so a queued batch would wait for
    // a turn that may never start. Wake it once with whatever has accumulated.
    if (agent !== undefined && agent.status === 'idle') {
      pending.push(entry)
      void flushNow(agent, false)
      return
    }
    // Reaching the cap is the documented moment to deliver instead of growing
    // without bound; with no owner there is nobody to deliver to, so the oldest
    // entry is dropped and the loss is reported rather than hidden.
    const outcome = pending.push(entry)
    if (outcome !== 'overflow') return
    if (agent !== undefined) {
      void flushNow(agent, false)
      return
    }
    const dropped = pending.drain()
    ctx.logger.warn(
      `dsh-ra2yr-agent(${config.serverName}): no target session; dropped `
      + `${String(dropped.reduce((total, item) => total + item.count, 0))} queued event(s)`)
  }

  // A turn can end without another step, so the pre-step hook alone would strand
  // a tail of notices until the user speaks again. Flush once on the transition.
  ctx.on('agent/status', ({ agent, status }) => {
    if (status !== 'idle' || pending.size === 0) return
    if (agent !== target()) return
    void flushNow(agent, false)
  })

  return { notify, setOwner }
}
