export type LearningWorkspace = {
    root: string;
    error?: never;
} | {
    root?: never;
    error: string;
};
/** Inspect only: activation must never initialize a user's HOME. */
export declare function learningWorkspace(env?: NodeJS.ProcessEnv): LearningWorkspace;
/** Read-only retrieval both roles may use. */
export declare const PLAYER_READ_TOOLS: Set<string>;
/** What the host adds to read the learning checkout and maintain it. */
export declare const HOST_MAINTENANCE_TOOLS: Set<string>;
/** Who is speaking: a player fights, a host manages matches and maintains the checkout. */
export type RoomRole = 'player' | 'host';
/** Dispatch backstop: scope masks do not constrain Agent-owned tools. */
export declare function roleToolDenial(name: string, args: unknown, role: RoomRole, toolPrefix: string): string | undefined;
