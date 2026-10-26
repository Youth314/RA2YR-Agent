/**
 * Bounded pending queue for server notices.
 *
 * Kept free of harness imports so the merge and overflow rules can be tested
 * without a running agent. Notices of the same name merge into one entry and
 * keep at most {@link MAX_SAMPLES} payloads.
 *
 * @module
 */

/** One notice payload as the server wrote it. */
export interface PendingSample {
  readonly notice: string
  readonly frame?: number
  readonly data?: unknown
  readonly urgent?: boolean
}

/** Notices merged under one name. */
export interface PendingEntry {
  readonly notice: string
  /** How many notices were merged under this name. */
  count: number
  /** Bounded payload samples, oldest first. */
  readonly samples: PendingSample[]
}

/** How many payload samples one merged entry keeps. */
export const MAX_SAMPLES = 8

/** Result of offering one notice to the queue. */
export type PushOutcome = 'merged' | 'queued' | 'overflow'

/**
 * Whether an arriving notice must be delivered at once instead of queued.
 *
 * Urgent news cuts the turn, an idle target has nothing to interrupt, and a
 * full queue is the documented moment to deliver rather than drop. With no
 * target there is nobody to deliver to, so the caller must bound the queue.
 */
export function deliversImmediately(
  urgent: boolean,
  status: string | undefined,
  queued: number,
  limit: number,
): boolean {
  if (status === undefined) return false
  return urgent || status === 'idle' || queued >= limit
}

export class PendingQueue {
  private readonly entries: PendingEntry[] = []

  constructor(private readonly limit: number) {
    if (!Number.isInteger(limit) || limit < 1) {
      throw new Error('pending limit must be a positive integer')
    }
  }

  /** Offer one notice; overflow means the caller must deliver now. */
  push(entry: PendingEntry): PushOutcome {
    const existing = this.entries.find(item => item.notice === entry.notice)
    if (existing !== undefined) {
      existing.count += entry.count
      for (const sample of entry.samples) {
        if (existing.samples.length >= MAX_SAMPLES) break
        existing.samples.push(sample)
      }
      return 'merged'
    }
    this.entries.push(entry)
    return this.entries.length > this.limit ? 'overflow' : 'queued'
  }

  /** Remove and return the oldest entry, or undefined when empty. */
  dropOldest(): PendingEntry | undefined {
    return this.entries.shift()
  }

  /** Remove and return every queued entry, oldest first. */
  drain(): PendingEntry[] {
    return this.entries.splice(0, this.entries.length)
  }

  /** Total notices represented, counting merges. */
  get count(): number {
    return this.entries.reduce((total, entry) => total + entry.count, 0)
  }

  get size(): number {
    return this.entries.length
  }
}
