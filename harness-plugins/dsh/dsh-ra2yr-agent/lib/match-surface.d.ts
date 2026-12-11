/**
 * Host-side RPC for the RA2YR match panel.
 *
 * The settings surface reads and writes the game configuration; this surface
 * drives the match lifecycle. It does not keep a second model of a match: the
 * MCP server owns registrations, processes and keys, and every read here is a
 * projection of `list_matches`/`get_seat_keys`. Mutations run as one background
 * job so a start that waits for every game port never blocks the browser
 * request, and a status poll never queues behind that start on the server's
 * lifecycle lane.
 *
 * @module dsh-ra2yr-agent/match-surface
 */
import type { MatchConfigView, MatchJobView, MatchKeysView, MatchProcessState, MatchSeatView, MatchView } from './match-view.ts';
export type { MatchConfigView, MatchJobView, MatchKeysView, MatchPanelStatus, MatchProcessState, MatchSeatKeyView, MatchSeatView, MatchView, } from './match-view.ts';
/** RPC channel this surface owns. */
export declare const MATCH_CHANNEL = "/api/ra2yr-match";
/** Every endpoint this surface owns. */
export declare const MATCH_METHODS: readonly ["ra2yr-match/status", "ra2yr-match/register", "ra2yr-match/start", "ra2yr-match/stop", "ra2yr-match/reset", "ra2yr-match/keys"];
/** Endpoint name carried in the client envelope. */
export type MatchMethod = (typeof MATCH_METHODS)[number];
/** One item of an MCP CallToolResult's content array. */
interface MatchContentItem {
    type?: unknown;
    text?: unknown;
}
/**
 * Minimal MCP call result this surface reads.
 *
 * Structural, not the SDK type, so the production connection and a test double
 * are both accepted without importing the client package here.
 */
export interface MatchToolResult {
    content?: readonly MatchContentItem[];
    structuredContent?: unknown;
    isError?: boolean;
}
/** The only connection capability this surface needs. */
export interface MatchConnection {
    callAs(caller: string, name: string, args: unknown): Promise<MatchToolResult>;
}
/** What one job reports when its MCP call returns. */
export interface MatchJobOutcome {
    message: string;
    /** The call returned, but the reported outcome was not a success. */
    failed?: boolean;
}
/** Everything a route handler needs; built once per plugin apply. */
export interface MatchRouteOptions {
    connection: () => MatchConnection | undefined;
    jobs: MatchJobRunner;
    /** Reads the saved configuration summary; supplied by the host entry. */
    config: () => MatchConfigSnapshot;
}
/** A missing or unreadable game configuration. */
export declare class MatchNoConfigError extends Error {
    constructor(message: string);
}
/** One lifecycle action is already running. */
export declare class MatchBusyError extends Error {
    constructor(kind: MatchJobView['kind']);
}
/** The MCP tool call itself failed, or returned something unusable. */
export declare class MatchToolError extends Error {
    constructor(message: string);
}
/** The payload did not name a match (or carried a bad `force`). */
export declare class MatchBadRequestError extends Error {
    constructor(message: string);
}
/**
 * Run at most one lifecycle action, and remember the last status snapshot.
 *
 * A status poll while a job runs returns the remembered matches instead of
 * calling `list_matches`: the MCP server serializes lifecycle calls, so polling
 * during a start would wait for that start and could not report its progress.
 */
export declare class MatchJobRunner {
    private current;
    private matches;
    private disposed;
    /** The latest job, copied so callers cannot mutate the running one. */
    snapshot(): MatchJobView | null;
    /** Whether an action owns the lifecycle lane right now. */
    busy(): boolean;
    /** Refuse a second action without touching the MCP server. */
    assertIdle(): void;
    /** Last successfully shaped `list_matches`, used while a job is running. */
    cachedMatches(): MatchView[];
    /** Replace the remembered matches after a successful status read. */
    remember(matches: MatchView[]): void;
    /**
     * Start one job in the background.
     * @param kind - action the panel asked for.
     * @param task - performs the MCP call and returns its readable outcome.
     * @returns the running job, before the task's result is known.
     * @throws MatchBusyError when another action is still running.
     */
    start(kind: MatchJobView['kind'], task: () => Promise<MatchJobOutcome>): MatchJobView;
    /** Drop the job and cached matches when the plugin is unloaded. */
    dispose(): void;
    private run;
}
/** One config read plus the parsed content the action guard needs. */
export interface MatchConfigSnapshot {
    view: MatchConfigView;
    content: Record<string, unknown> | null;
    /** Why the path could not be resolved or the file could not be parsed. */
    error: string | null;
}
/**
 * Shape the configuration summary from parsed file content.
 * @param path - resolved config path.
 * @param exists - whether the file exists on disk.
 * @param content - parsed document, or null when missing/unreadable.
 * @param parseError - why the file could not be read, or null when it parsed.
 * @returns the panel's config row.
 */
export declare function configView(path: string, exists: boolean, content: Record<string, unknown> | null, parseError?: string | null): MatchConfigView;
/**
 * Project a `list_matches` result into panel rows.
 * @param value - parsed MCP output with a `matches` array.
 * @returns one view per registered match.
 * @throws MatchToolError when the output is not the expected object.
 */
export declare function shapeMatches(value: unknown): MatchView[];
/**
 * Project one match record from `list_matches`.
 * @param value - one element of the MCP `matches` array.
 * @param position - fallback id when the record has no `match` field.
 * @returns the match, its aggregate state and its seats.
 */
export declare function shapeMatch(value: unknown, position?: number): MatchView;
/**
 * Project one seat record from `list_matches`.
 * @param value - one seat record (`seat`, `name`, `port`, `process`, binding fields).
 * @param position - fallback index when the record has no `seat` number.
 * @returns the seat view, with its process state and message.
 */
export declare function shapeSeat(value: unknown, position?: number): MatchSeatView;
/**
 * Project a `get_seat_keys` result.
 * @param value - parsed MCP output with a `seats` array.
 * @param requested - match asked for, used when the tool omits its id.
 * @returns the match id and each seat's key when the tool still has one.
 */
export declare function shapeSeatKeys(value: unknown, requested: string): MatchKeysView;
/** Map one process/aggregate state string into the panel vocabulary. */
export declare function mapProcessState(value: unknown): MatchProcessState;
/**
 * Parse one MCP CallToolResult.
 * @param result - the tool result.
 * @returns `structuredContent` first, else the JSON text content.
 * @throws MatchToolError with the server's text when `isError` is true.
 */
export declare function readToolValue(result: MatchToolResult): unknown;
/**
 * Answer one authenticated POST on the match channel.
 * @param request - the carrier-admitted request.
 * @param method - endpoint this route owns.
 * @param options - connection lookup and the shared job runner.
 * @returns the Connection envelope, or a bare 4xx for a malformed call.
 */
export declare function matchResponse(request: Request, method: string, options: MatchRouteOptions): Promise<Response>;
