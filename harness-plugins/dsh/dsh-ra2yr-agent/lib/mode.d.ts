/**
 * Review mode: what a finished battle session is granted, and what it is told.
 *
 * Applied mode comes from the durable Session projection, not an Agent's
 * lifetime. Its notice joins the applying pre-step, while required runtime
 * context states the same mode on each request without rewriting history.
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
/** Build a notice for the same pre-step that applies the durable selection. */
export declare function modeNotice(review: boolean): {
    content: {
        type: "text";
        text: string;
    }[];
    source: {
        kind: "ra2yr-mode";
        mode: "review" | "battle";
    };
} & Pick<import("@deepseek-ai/dsh-llm").UserMessage, "id" | "role">;
/**
 * Register the mode statement as required runtime context.
 * @param ctx - profile-root plugin context owning the registration.
 * @param isReview - whether one Agent currently holds the grant.
 */
export declare function registerModeContext(ctx: Context, isReview: (agent: Agent) => boolean, isRoom: (agent: Agent) => boolean, cwdOf: (agent: Agent) => string): void;
