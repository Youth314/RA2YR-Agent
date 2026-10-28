/**
 * How much of a preparation a configuration change actually requires.
 *
 * The preparation script can rewrite a single generated file, which skips the
 * verification and copy pass over a multi-gigabyte directory. Choosing that
 * scope needs only the digests, so it lives here without touching the host.
 *
 * @module dsh-ra2yr-agent/prepare-scope
 */
/**
 * Decide how much work the changed sections require.
 * @param previous - what the last successful run consumed, or null when unknown.
 * @param next - what the current configuration describes.
 * @returns `spawn` when only spawn.ini moved, otherwise `full`.
 */
export function prepareScope(previous, next) {
    if (previous === null)
        return 'full';
    if (previous.map !== next.map || previous.display !== next.display
        || previous.runtime !== next.runtime) {
        return 'full';
    }
    return previous.spawn === next.spawn ? 'full' : 'spawn';
}
