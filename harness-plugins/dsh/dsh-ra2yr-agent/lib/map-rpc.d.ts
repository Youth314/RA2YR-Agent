/** The same list drives host route registration and map request dispatch. */
export declare const MAP_METHODS: readonly string[];
/** Validate browser drafts without requiring them to be saved before browsing. */
export declare function mapReply(method: string, payload: unknown, saved: Record<string, unknown> | null): Record<string, unknown>;
