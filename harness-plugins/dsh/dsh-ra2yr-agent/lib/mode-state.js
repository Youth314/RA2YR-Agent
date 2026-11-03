import { appendPluginRecord, pluginRecordOf, SessionSeq } from '@deepseek-ai/dsh-session';
import { z } from 'zod';
const SELECTED = 'plugin:ra2yr-mode/selected';
const APPLIED = 'plugin:ra2yr-mode/applied';
// Lifecycle exclusion only: mode values remain exclusively in native projections.
const temporarySessions = new WeakSet();
const modeSchema = z.enum(['battle', 'review']);
const payloadSchema = z.object({ mode: modeSchema }).strict();
const stateSchema = z.object({ selected: modeSchema, applied: modeSchema.nullable() }).strict();
const viewSchema = stateSchema.extend({ pending: z.boolean() });
export const modeProjectionDefinition = {
    key: 'ra2yrMode',
    stateVersion: 1,
    stateSchema,
    init: () => ({ selected: 'battle', applied: null }),
    apply(state, event) {
        const record = pluginRecordOf(event);
        if (record?.type !== SELECTED && record?.type !== APPLIED)
            return state;
        const { mode } = payloadSchema.parse(record.data);
        // Even a repeated intent confirms its durable sequence to native clients.
        if (record.type === SELECTED)
            return { ...state, selected: mode };
        return state.applied === mode ? state : { ...state, applied: mode };
    },
    wire: {
        viewSchema,
        view: (state) => ({ ...state, pending: state.selected !== state.applied }),
    },
};
/** Read only the registered native projection; missing registration is a composition error. */
export function modeState(ctx, session) {
    const state = ctx.sessionProjections.stateOf(session, 'ra2yrMode');
    if (state === undefined)
        throw new Error('ra2yr-mode: session projection is not registered');
    return state;
}
/** Commit intent without resuming or adopting the target Session's Agent. */
export async function selectMode(ctx, id, mode, signal) {
    const payload = payloadSchema.parse({ mode });
    signal?.throwIfAborted();
    const live = ctx.sessions.get(id);
    if (live !== undefined) {
        if (temporarySessions.has(live)) {
            // Same name the persistence service uses for an owned writer, so callers
            // have one conflict contract without this module importing that package.
            const conflict = new Error(`session "${id}" already has a RA2YR mode writer`);
            conflict.name = 'SessionAlreadyOwnedError';
            throw conflict;
        }
        const seq = appendPluginRecord(live, SELECTED, payload);
        if (!await ctx.sessions.flush(live))
            throw new Error('ra2yr-mode: no Session durability listener');
        return { cold: false, seq };
    }
    const options = signal === undefined ? undefined : { signal };
    const handle = await ctx.sessionPersistence.open(id, 'write', options);
    let detach;
    let temporary;
    try {
        const { events, eventState } = await handle.read(undefined, undefined, options);
        signal?.throwIfAborted();
        let seed = [...events];
        if (events.at(-1)?.type !== 'session/end-seed') {
            // Native restore would append this ordinary resume marker before enter().
            // Persist its exact envelope first so unpublished constructor work cannot
            // leave the live router one sequence ahead of the durable prefix.
            const marker = Object.freeze({
                type: 'session/end-seed', seq: SessionSeq(events.length), time: Date.now(),
                data: Object.freeze({}),
            });
            await handle.append([marker], options);
            seed = [...events, marker];
        }
        signal?.throwIfAborted();
        const session = ctx.sessions.prepare(id, {
            seed, meta: handle.header, inheritedEventCount: handle.inheritedEventCount, eventState,
        });
        // Enter only for the synchronous publication capability. Do not announce:
        // no Agent activation or session/created/session/disposed side effects.
        temporary = session;
        temporarySessions.add(session);
        detach = ctx.sessions.enter(session);
        const seq = appendPluginRecord(session, SELECTED, payload);
        if (!await ctx.sessions.flush(session))
            throw new Error('ra2yr-mode: no Session durability listener');
        // A committed intent must become durable even if the HTTP caller disconnects.
        await handle.flush();
        return { cold: true, seq };
    }
    finally {
        try {
            detach?.();
        }
        finally {
            if (temporary !== undefined)
                temporarySessions.delete(temporary);
            await handle.close();
        }
    }
}
/** Acknowledge the mode used at the accepted model-request boundary. */
export function recordAppliedMode(session, mode) {
    return appendPluginRecord(session, APPLIED, payloadSchema.parse({ mode }));
}
