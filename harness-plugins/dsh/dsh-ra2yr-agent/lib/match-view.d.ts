/**
 * View types shared by the match panel's host RPC and its browser section.
 *
 * This module is deliberately pure: the browser half imports it, so it must not
 * reach for Node built-ins, host-only modules, or any runtime state. The host
 * surface re-exports these types so existing imports keep working.
 *
 * @module dsh-ra2yr-agent/match-view
 */
/** Process state after mapping the MCP server's vocabulary into the panel's. */
export type MatchProcessState = 'starting' | 'running' | 'stopped' | 'error' | 'unknown';
/** One seat of one match, without its key. */
export interface MatchSeatView {
    index: number;
    name: string;
    port: number;
    bound: boolean;
    holder: string | null;
    state: MatchProcessState;
    /** Whether the seat's service port already answers, so a player may connect. */
    engineReady: boolean;
    message?: string;
}
/** One registered match, or an empty placeholder when it has no seats. */
export interface MatchView {
    id: string;
    name: string;
    state: MatchProcessState | 'partial' | 'empty';
    running: boolean;
    seats: MatchSeatView[];
}
/** The one lifecycle action currently running, if any. */
export interface MatchJobView {
    kind: 'register' | 'start' | 'stop' | 'reset';
    state: 'running' | 'done' | 'failed';
    message?: string;
    startedAt: number;
    finishedAt?: number;
}
/** The saved configuration summary the panel needs before any action. */
export interface MatchConfigView {
    path: string;
    exists: boolean;
    map: string | null;
    players: number;
    /** Why the file cannot be used, or null when it parses. */
    parseError: string | null;
}
/** One `ra2yr-match/status` snapshot. Keys are never part of it. */
export interface MatchPanelStatus {
    config: MatchConfigView;
    matches: MatchView[];
    job: MatchJobView | null;
    /** Whether the MCP child answered this read; `unavailable` keeps the cache. */
    mcp: 'ready' | 'unavailable';
    mcpError?: string;
}
/** One `ra2yr-match/keys` row; the key is omitted when the tool has none. */
export interface MatchSeatKeyView {
    index: number;
    name: string;
    key?: string;
}
/** One `ra2yr-match/keys` result. */
export interface MatchKeysView {
    match: string;
    seats: MatchSeatKeyView[];
}
