export type LearningWorkspace = {
    root: string;
    error?: never;
} | {
    root?: never;
    error: string;
};
/** Inspect only: activation must never initialize a user's HOME. */
export declare function learningWorkspace(env?: NodeJS.ProcessEnv): LearningWorkspace;
export declare const BATTLE_READ_TOOLS: Set<string>;
export declare const REVIEW_TOOLS: Set<string>;
/** Dispatch backstop: scope masks do not constrain Agent-owned tools. */
export declare function modeToolDenial(name: string, args: unknown, review: boolean, toolPrefix: string): string | undefined;
