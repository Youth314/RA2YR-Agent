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
  /** The `spawn` block, which only affects spawn.ini. */
  spawn: string
  /** The map path and its bytes, which affect the spawn map and spawn.ini. */
  map: string
  /** The `display` block, which affects the wrapper files. */
  display: string
  /** Paths, the preparation script and the inputs that force a full rebuild. */
  runtime: string
}

/**
 * Decide how much work the changed sections require.
 * @param previous - what the last successful run consumed, or null when unknown.
 * @param next - what the current configuration describes.
 * @returns `spawn` when only spawn.ini moved, otherwise `full`.
 */
export function prepareScope(previous: PrepareSections | null,
                             next: PrepareSections): 'spawn' | 'full' {
  if (previous === null) return 'full'
  if (previous.map !== next.map || previous.display !== next.display
      || previous.runtime !== next.runtime) {
    return 'full'
  }
  return previous.spawn === next.spawn ? 'full' : 'spawn'
}
