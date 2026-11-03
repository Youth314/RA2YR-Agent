export interface MaskScope {
    restrict(filter: {
        allow?: readonly string[];
        deny?: readonly string[];
    }): () => void;
}
export interface MaskAgent {
    readonly ctx: {
        readonly tools: MaskScope;
    };
}
export interface PolicyEnvironment<A extends MaskAgent> {
    composedPreset(agent: A): string | undefined;
    /** Parent scope tools only: never include this Agent's own registrations. */
    inheritedToolNames(agent: A): readonly string[];
    liveAgents(): readonly A[];
}
export interface PolicyConfig {
    readonly presetIds: readonly string[];
    readonly toolPrefix: string;
}
export declare class SurfacePolicy<A extends MaskAgent> {
    #private;
    constructor(environment: PolicyEnvironment<A>, config: PolicyConfig);
    reconcile(agent: A): void;
    reconcileAll(): void;
    release(agent: A): void;
    restore(agent: A): void;
    isReleased(agent: A): boolean;
    forget(agent: A): void;
    dispose(): void;
}
