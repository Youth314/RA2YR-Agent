/** Durable RA2YR mode selection and request-boundary acknowledgement. */
import type { Context } from '@deepseek-ai/cordis';
import type { Session, SessionEvent, SessionId } from '@deepseek-ai/dsh-session';
import { z } from 'zod';
import type { Mode, ModeProjection, ModeState } from './mode-types.ts';
export declare const modeProjectionDefinition: {
    key: "ra2yrMode";
    stateVersion: number;
    stateSchema: z.ZodObject<{
        selected: z.ZodEnum<{
            review: "review";
            battle: "battle";
        }>;
        applied: z.ZodNullable<z.ZodEnum<{
            review: "review";
            battle: "battle";
        }>>;
    }, z.core.$strict>;
    init: () => ModeState;
    apply(state: ModeState, event: SessionEvent): ModeState;
    wire: {
        viewSchema: z.ZodObject<{
            selected: z.ZodEnum<{
                review: "review";
                battle: "battle";
            }>;
            applied: z.ZodNullable<z.ZodEnum<{
                review: "review";
                battle: "battle";
            }>>;
            pending: z.ZodBoolean;
        }, z.core.$strict>;
        view: (state: ModeState) => ModeProjection;
    };
};
/** Read only the registered native projection; missing registration is a composition error. */
export declare function modeState(ctx: Context, session: Session): ModeState;
/** Commit intent without resuming or adopting the target Session's Agent. */
export declare function selectMode(ctx: Context, id: SessionId, mode: Mode, signal?: AbortSignal): Promise<{
    cold: boolean;
    seq: number;
}>;
/** Acknowledge the mode used at the accepted model-request boundary. */
export declare function recordAppliedMode(session: Session, mode: Mode): number;
