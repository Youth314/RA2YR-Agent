import type { NoticeEnvelope } from './notice.js'

/** Per-session routing cursor for a seat's current match. */
export interface RouteState {
  match: string | undefined
  ended: boolean
}

export interface RouteDecision {
  accepted: boolean
  reset: boolean
}

/** Accept only current-match notices; a new match resets the channel. */
export function advanceRoute(state: RouteState, envelope: NoticeEnvelope): RouteDecision {
  let reset = false
  if (envelope.match !== undefined && state.match !== envelope.match) {
    state.match = envelope.match
    state.ended = false
    reset = true
  }
  if (envelope.match !== undefined && state.ended) return { accepted: false, reset }
  if (envelope.match !== undefined && envelope.notice === 'match_ended') state.ended = true
  return { accepted: true, reset }
}
