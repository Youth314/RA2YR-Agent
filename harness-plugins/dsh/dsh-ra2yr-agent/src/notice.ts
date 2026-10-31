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
  /** Session that currently controls the seat this notice belongs to. */
  readonly target?: string
  /** Seat epoch when the notice was produced; older epochs are stale. */
  readonly epoch?: number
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
    ...(typeof candidate.target === 'string' && candidate.target !== ''
      ? { target: candidate.target } : {}),
    ...(typeof candidate.epoch === 'number' ? { epoch: candidate.epoch } : {}),
    ...(typeof candidate.match === 'string' && candidate.match !== ''
      ? { match: candidate.match } : {}),
  }
  return envelope
}
