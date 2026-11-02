/**
 * How much of a preparation a configuration change actually requires.
 *
 * The preparation script can rewrite a single generated file, which skips the
 * verification and copy pass over a multi-gigabyte directory. Choosing that
 * scope needs only the digests, so it lives here without touching the host.
 *
 * @module dsh-ra2yr-agent/prepare-scope
 */

import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/** The parts a preparation depends on, digested so an update can be scoped. */
export interface PrepareSections {
  /** The `spawn` block: spawn.ini plus the seat record and the probe port. */
  spawn: string
  /** The map path and its bytes, which affect the spawn map and spawn.ini. */
  map: string
  /** The `display` block, which affects the wrapper files. */
  display: string
  /** Paths, the preparation script and the inputs that force a full rebuild. */
  runtime: string
}

/** The preparation state one prepared directory records. */
export interface PreparedState {
  /** Digest of everything the run consumed. */
  fingerprint: string
  /** The four sections the fingerprint is made of. */
  sections: PrepareSections
}

/** Hash bytes, or a stable marker for unavailable files. */
function fileDigest(path: string): string {
  try {
    return createHash('sha256').update(readFileSync(path)).digest('hex')
  } catch {
    return 'missing'
  }
}

function sectionDigest(value: unknown): string {
  return createHash('sha256').update(JSON.stringify(value ?? null)).digest('hex')
}

/** Only game preparation inputs contribute; maps_dir is a browsing preference. */
export function prepareSections(script: string, content: Record<string, unknown>): PrepareSections {
  const mapFile = typeof content.map_file === 'string' ? content.map_file : ''
  const artifacts = typeof content.artifacts_dir === 'string' ? content.artifacts_dir : ''
  // The directory shape decides which directories a run touches, so a pool root
  // or an explicit list counts as a runtime input just like a target_dir. Both
  // are normalized the way the resolver reads them, so a trailing slash or a
  // reordered object does not force a needless full pass.
  const root = typeof content.instances_root === 'string'
    ? content.instances_root.replace(/\/+$/, '')
    : ''
  const instances = Array.isArray(content.instances)
    ? content.instances.map((entry) => {
      if (typeof entry !== 'object' || entry === null) return ''
      const item = entry as { target_dir?: unknown, port?: unknown }
      return `${String(item.target_dir ?? '').replace(/\/+$/, '')}|${String(item.port ?? '')}`
    }).join(',')
    : ''
  const paths = ['source_dir', 'target_dir', 'spawner_archive', 'artifacts_dir',
    'windows_python', 'port']
    .map(key => `${key}=${String(content[key] ?? '')}`)
    .concat([`instances_root=${root}`, `instances=${instances}`])
    .join('|')
  return {
    map: `${mapFile}|${fileDigest(mapFile)}`,
    // The seat decides which agent slot this instance plays, so it changes spawn.ini only.
    spawn: sectionDigest({ spawn: content.spawn, seat: content.seat }),
    display: sectionDigest(content.display),
    // The engine artifacts are an input like the script: a rebuilt DLL must
    // reach the prepared directories instead of looking already prepared.
    runtime: `${fileDigest(script)}|${paths}|artifacts=${
      artifacts === '' ? 'missing' : fileDigest(join(artifacts, 'manifest.json'))}`,
  }
}

/**
 * Bumped when the scope of a section changes, so a record written by an older
 * rule cannot claim the current configuration is already prepared.
 */
const SCOPE_VERSION = 3

/** The skip decision and scope decision share exactly the same inputs. */
export function prepareFingerprint(sections: PrepareSections): string {
  return sectionDigest({ version: SCOPE_VERSION, ...sections })
}

/** Sections every prepared directory agrees on, or null when they differ. */
export function commonSections(states: readonly (PreparedState | null)[]): PrepareSections | null {
  const first = states[0]
  if (states.length === 0 || first === null || first === undefined) return null
  const same = states.every(state => state !== null
    && state.sections.map === first.sections.map
    && state.sections.spawn === first.sections.spawn
    && state.sections.display === first.sections.display
    && state.sections.runtime === first.sections.runtime)
  return same ? first.sections : null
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
