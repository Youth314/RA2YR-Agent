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
/**
 * Deliver one message to a settled child by cold-resuming it.
 * @param deps - parent lookup, the subagent service and a logger.
 * @param target - session id of the child to resume.
 * @param text - the message to deliver.
 * @returns whether the subagent service accepted it.
 */
export async function deliverToSettled(deps, target, text) {
    const sender = deps.sender();
    if (sender === undefined)
        return false;
    const parent = deps.parentOf(target);
    if (parent === undefined)
        return false;
    const controller = new AbortController();
    const timer = setTimeout(() => { controller.abort(); }, deps.timeoutMs ?? 30_000);
    try {
        await sender(parent, target, text, controller.signal);
        return true;
    }
    catch (error) {
        deps.warn(`cold delivery failed: ${String(error)}`);
        return false;
    }
    finally {
        clearTimeout(timer);
    }
}
