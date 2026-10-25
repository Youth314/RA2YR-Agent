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

import type { Context } from '@deepseek-ai/cordis'
import type { Agent } from '@deepseek-ai/dsh-agent'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import type { ContextFormed } from '@deepseek-ai/dsh-llm'
import { SessionId } from '@deepseek-ai/dsh-session'
import type { UserMessage } from '@deepseek-ai/dsh-llm'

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

/** How many payload samples one merged entry keeps. */
const MAX_SAMPLES = 8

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
export function createBridge(ctx: Context, config: BridgeConfig): (params: unknown) => void {
  const queue: QueueEntry[] = []
  const prefix = `mcp__${config.serverName}__`

  const target = (): Agent | undefined => {
    const explicit = config.targetSession.trim()
    if (explicit !== '') return ctx.agents.get(SessionId(explicit))
    const mounted = ctx.agents.roots().filter(agent =>
      ctx.tools.schemas(agent).some(tool => tool.name.startsWith(prefix)))
    if (mounted.length === 1) return mounted[0]
    const idle = mounted.filter(agent => agent.status === 'idle')
    return idle.length === 1 ? idle[0] : undefined
  }

  const drain = (): QueueEntry[] => {
    const entries = queue.slice()
    queue.length = 0
    return entries
  }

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
    if (queue.length === 0 || decision.kind !== 'enter') return decision
    if (agent !== target()) return decision
    const events = drain()
    return { kind: 'enter', messages: [...decision.messages, message(events, false)] }
  })

  /**
   * Retry a queued batch when no target could be resolved yet.
   *
   * Events can arrive while the plugin is activating, before any Session has
   * this server's tools. Without this, such a batch waits for an unrelated
   * turn or a status change that may never come.
   */
  let retry: ReturnType<typeof setTimeout> | undefined
  let retries = 0
  const RETRY_DELAY_MS = 1_000
  const MAX_RETRIES = 30
  const scheduleFlush = (): void => {
    if (retry !== undefined) return
    if (retries >= MAX_RETRIES) {
      ctx.logger.warn(
        `dsh-ra2yr-agent(${config.serverName}): ${String(queue.length)} queued event(s) `
        + 'have no target session; set targetSession to deliver them')
      return
    }
    retry = setTimeout(() => {
      retry = undefined
      retries += 1
      const agent = target()
      if (agent === undefined || queue.length === 0) {
        scheduleFlush()
        return
      }
      retries = 0
      void flushNow(agent, false)
    }, RETRY_DELAY_MS)
  }
  ctx.effect(() => () => {
    if (retry !== undefined) clearTimeout(retry)
    retry = undefined
  }, 'ra2yr-agent.retry')

  // Idle is the other delivery point: a queued batch would otherwise wait for a
  // turn that may never start.
  ctx.on('agent/status', (payload) => {
    if (payload.status !== 'idle' || queue.length === 0) return
    if (payload.agent !== target()) return
    retries = 0
    void flushNow(payload.agent, false)
  })

  return (params: unknown): void => {
    const envelope = readEnvelope(params)
    if (envelope === undefined) return
    const agent = target()
    const entry: QueueEntry = { notice: envelope.notice, count: 1, samples: [envelope] }
    // An idle agent starts a fresh turn: nothing to interrupt.
    if (agent !== undefined && agent.status === 'idle') {
      retries = 0
      void flushNow(agent, false, entry)
      return
    }
    // An active turn is only cut short when asked, or when the queue would
    // otherwise keep growing behind a long tool call.
    if (agent !== undefined && (envelope.urgent === true
        || queue.length + 1 >= config.maxPending)) {
      void flushNow(agent, true, entry)
      return
    }
    const existing = queue.find(item => item.notice === envelope.notice)
    if (existing === undefined) {
      queue.push(entry)
    } else {
      existing.count += 1
      if (existing.samples.length < MAX_SAMPLES) existing.samples.push(envelope)
    }
    if (agent === undefined) scheduleFlush()
  }
}
