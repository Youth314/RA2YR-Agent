import type { NoticeEnvelope } from './notice.js'

/** Per-session routing cursor for a seat's current match. */
export interface RouteState {
  match: string | undefined
  epoch: number
  ended: boolean
}

export interface RouteDecision {
  accepted: boolean
  reset: boolean
}

/** Accept only current-match notices and reset epochs between match registrations. */
export function advanceRoute(state: RouteState, envelope: NoticeEnvelope): RouteDecision {
  let reset = false
  if (envelope.match !== undefined && state.match !== envelope.match) {
    state.match = envelope.match
    state.epoch = -1
    state.ended = false
    reset = true
  }
  if (envelope.match !== undefined && state.ended) return { accepted: false, reset }
  if (envelope.epoch !== undefined) {
    if (envelope.epoch < state.epoch) return { accepted: false, reset }
    if (state.epoch >= 0 && envelope.epoch > state.epoch) reset = true
    state.epoch = envelope.epoch
  }
  if (envelope.match !== undefined && envelope.notice === 'match_ended') state.ended = true
  return { accepted: true, reset }
}
