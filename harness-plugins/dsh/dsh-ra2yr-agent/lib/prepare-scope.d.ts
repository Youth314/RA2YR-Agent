/**
 * How much of a preparation a configuration change actually requires.
 *
 * The preparation script can rewrite a single generated file, which skips the
 * verification and copy pass over a multi-gigabyte directory. Choosing that
 * scope needs only the digests, so it lives here without touching the host.
 *
 * @module dsh-ra2yr-agent/prepare-scope
 */
/** The parts a preparation depends on, digested so an update can be scoped. */
export interface PrepareSections {
    /** The `spawn` block: spawn.ini plus the seat record and the probe port. */
    spawn: string;
    /** The map path and its bytes, which affect the spawn map and spawn.ini. */
    map: string;
    /** The `display` block, which affects the wrapper files. */
    display: string;
    /** Paths, the preparation script and the inputs that force a full rebuild. */
    runtime: string;
}
/** The preparation state one prepared directory records. */
export interface PreparedState {
    /** Digest of everything the run consumed. */
    fingerprint: string;
    /** The four sections the fingerprint is made of. */
    sections: PrepareSections;
}
/** Only game preparation inputs contribute; maps_dir is a browsing preference. */
export declare function prepareSections(script: string, content: Record<string, unknown>): PrepareSections;
/** The skip decision and scope decision share exactly the same inputs. */
export declare function prepareFingerprint(sections: PrepareSections): string;
/** Sections every prepared directory agrees on, or null when they differ. */
export declare function commonSections(states: readonly (PreparedState | null)[]): PrepareSections | null;
/**
 * Decide how much work the changed sections require.
 * @param previous - what the last successful run consumed, or null when unknown.
 * @param next - what the current configuration describes.
 * @returns `spawn` when only spawn.ini moved, otherwise `full`.
 */
export declare function prepareScope(previous: PrepareSections | null, next: PrepareSections): 'spawn' | 'full';
