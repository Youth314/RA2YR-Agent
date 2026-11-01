/**
 * One notice as the server wrote it into the notification payload.
 *
 * Kept free of harness imports so the routing fields can be tested without a
 * running host, and so the shape the server emits lives in one place.
 *
 * @module dsh-ra2yr-agent/notice
 */
export interface NoticeEnvelope {
    readonly notice: string;
    readonly frame?: number;
    readonly data?: unknown;
    readonly urgent?: boolean;
    /** Session that currently controls the seat this notice belongs to. */
    readonly target?: string;
    /** Seat epoch when the notice was produced; older epochs are stale. */
    readonly epoch?: number;
    /** Match registration that produced the notice; prevents cross-match delivery. */
    readonly match?: string;
}
/** Narrow an untrusted notification payload to an envelope. */
export declare function readEnvelope(params: unknown): NoticeEnvelope | undefined;
