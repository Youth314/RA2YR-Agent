/** Preserve static role lists while admitting only explicitly tagged extensions. */
export declare function selectTools<T extends {
    name: string;
    _meta?: Record<string, unknown> | undefined;
}>(available: readonly T[], names: readonly string[], includeExtensions: boolean): T[];
