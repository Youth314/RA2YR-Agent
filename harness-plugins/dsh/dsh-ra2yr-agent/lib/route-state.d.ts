import type { NoticeEnvelope } from './notice.js';
/** Per-session routing cursor for a seat's current match. */
export interface RouteState {
    match: string | undefined;
    ended: boolean;
}
export interface RouteDecision {
    accepted: boolean;
    reset: boolean;
}
/** Accept only current-match notices; a new match resets the channel. */
export declare function advanceRoute(state: RouteState, envelope: NoticeEnvelope): RouteDecision;
