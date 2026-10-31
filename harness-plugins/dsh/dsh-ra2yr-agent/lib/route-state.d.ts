import type { NoticeEnvelope } from './notice.js';
/** Per-session routing cursor for a seat's current match. */
export interface RouteState {
    match: string | undefined;
    epoch: number;
    ended: boolean;
}
export interface RouteDecision {
    accepted: boolean;
    reset: boolean;
}
/** Accept only current-match notices and reset epochs between match registrations. */
export declare function advanceRoute(state: RouteState, envelope: NoticeEnvelope): RouteDecision;
