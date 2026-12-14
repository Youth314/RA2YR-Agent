/**
 * One notice as the server wrote it into the notification payload.
 *
 * Kept free of harness imports so the routing fields can be tested without a
 * running host, and so the shape the server emits lives in one place.
 *
 * @module dsh-ra2yr-agent/notice
 */

export interface NoticeEnvelope {
  readonly notice: string
  readonly frame?: number
  readonly data?: unknown
  readonly urgent?: boolean
  /** Event name as the server recorded it; mirrors the polled ledger entry. */
  readonly event?: string
  /** Ledger id of the event, so a notice can be reconciled with poll results. */
  readonly id?: number
  /** True when the event interrupted the game loop. */
  readonly interrupt?: boolean
  /** Name of the subscription that matched. */
  readonly subscription?: string
  /** EVA hints for the fact, as a list of {key} objects. */
  readonly perception?: unknown
  /** Session that currently controls the seat this notice belongs to. */
  readonly target?: string
  /** Match registration that produced the notice; prevents cross-match delivery. */
  readonly match?: string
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
    ...(typeof candidate.event === 'string' && candidate.event !== ''
      ? { event: candidate.event } : {}),
    ...(typeof candidate.id === 'number' ? { id: candidate.id } : {}),
    ...(typeof candidate.interrupt === 'boolean' ? { interrupt: candidate.interrupt } : {}),
    ...(typeof candidate.subscription === 'string' && candidate.subscription !== ''
      ? { subscription: candidate.subscription } : {}),
    ...(candidate.perception === undefined ? {} : { perception: candidate.perception }),
    ...(typeof candidate.target === 'string' && candidate.target !== ''
      ? { target: candidate.target } : {}),
    ...(typeof candidate.match === 'string' && candidate.match !== ''
      ? { match: candidate.match } : {}),
  }
  return envelope
}
