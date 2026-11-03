/**
 * Review mode: what a finished battle session is granted, and what it is told.
 *
 * A preset cannot change mid-conversation, so the same Agent is switched by
 * lifting its tool mask instead: the harness sees the additions, reports them
 * for the next request, and the model keeps its history. The mode statement
 * travels as a required runtime context — it is appended after retained history
 * — so switching does not rewrite the cached system-prompt prefix.
 *
 * @module dsh-ra2yr-agent/mode
 */
import type { Agent } from '@deepseek-ai/dsh-agent';
import type { Context } from '@deepseek-ai/cordis';
declare module '@deepseek-ai/dsh-llm' {
    interface MessageSourceMap {
        /** The mode switch announced to one Agent. */
        'ra2yr-mode': {
            readonly kind: 'ra2yr-mode';
            readonly mode: 'review' | 'battle';
        };
    }
}
/** Runtime-context slot; sits beside the approval policy's entry. */
export declare const MODE_CONTEXT_NAME = "ra2yr:mode";
/** Ascending position among runtime contexts. */
export declare const MODE_CONTEXT_ORDER = 118;
/**
 * Announce the switch in the conversation.
 *
 * The message queues for the next model step, so it never interrupts a reply
 * that is already streaming.
 * @param agent - the Agent whose mode changed.
 * @param review - whether editing tools were just granted.
 */
export declare function announceMode(agent: Agent, review: boolean): void;
/**
 * Register the mode statement as required runtime context.
 * @param ctx - profile-root plugin context owning the registration.
 * @param isReview - whether one Agent currently holds the grant.
 */
export declare function registerModeContext(ctx: Context, isReview: (agent: Agent) => boolean, isRoom: (agent: Agent) => boolean, cwdOf: (agent: Agent) => string): void;
