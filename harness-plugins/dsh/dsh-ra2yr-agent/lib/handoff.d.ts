/**
 * Delivery to a child whose Agent is no longer live.
 *
 * A settled subagent keeps its session but loses its Agent, so a plain
 * `followup` has nothing to wake. The subagent service resumes such a child
 * from persistence; this module holds that decision and its failure handling
 * without harness imports so it can be tested directly.
 *
 * @module dsh-ra2yr-agent/handoff
 */
/** What the bridge must supply to reach a settled child. */
export interface HandoffDeps {
    /** The live parent Agent of one child, or undefined when it cannot be found. */
    parentOf(target: string): unknown | undefined;
    /** Call the subagent service, or undefined when that service is absent. */
    sender(): ((parent: unknown, target: string, text: string, signal: AbortSignal) => Promise<unknown>) | undefined;
    /** Report a refusal; a caller has no other channel for this failure. */
    warn(message: string): void;
    /** How long a delivery may take before it is abandoned. */
    timeoutMs?: number;
}
/**
 * Deliver one message to a settled child by cold-resuming it.
 * @param deps - parent lookup, the subagent service and a logger.
 * @param target - session id of the child to resume.
 * @param text - the message to deliver.
 * @returns whether the subagent service accepted it.
 */
export declare function deliverToSettled(deps: HandoffDeps, target: string, text: string): Promise<boolean>;
