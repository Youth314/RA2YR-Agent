/** Preserve static tool lists while an empty list publishes everything. */
export declare function selectTools<T extends {
    name: string;
}>(available: readonly T[], names: readonly string[]): T[];
