/**
 * Select the system-prompt sections a battle turn may carry.
 *
 * Kept free of harness imports so the rule can be tested without a running
 * agent. Registered MCP instructions and plugin guidance are prompt sections
 * contributed by their own rows, so narrowing a battle Agent's tools does not
 * narrow its prompt: the sections are filtered here, by name, from an explicit
 * allow list. An allow list is what keeps this independent of section names
 * this package does not own.
 *
 * @module dsh-ra2yr-agent/sections
 */

/** Section contributed by the harness itself. */
export const HARNESS_IDENTITY_SECTION = 'harness:identity'

/** Section contributed by a scoped persona row. */
export const PERSONA_PREFIX_SECTION = 'deployment:persona-prefix'

/** Section contributed by a scoped persona row. */
export const PERSONA_SUFFIX_SECTION = 'deployment:persona-suffix'

/** Sections a battle Agent keeps unless the row overrides the list. */
export const DEFAULT_KEPT_SECTIONS: readonly string[] = [
  HARNESS_IDENTITY_SECTION,
  PERSONA_PREFIX_SECTION,
  PERSONA_SUFFIX_SECTION,
]

/** Guidance sections owned by the maintenance tools the host mounts. */
export const HOST_TOOL_SECTIONS: readonly string[] = [
  'tool:bash',
  'tool:read',
  'tool:write',
  'tool:edit',
  'tool:glob',
  'tool:grep',
  'tool:web_search',
  'tool:web_fetch',
]

/**
 * Sections a host Agent keeps. The host mounts maintenance tools whose own
 * sections must survive, while the profile's unrelated plugins (CodeGraph,
 * GitHub MCP, runtime guidance) stay out just as they do for a player.
 */
export const DEFAULT_HOST_KEPT_SECTIONS: readonly string[] = [
  ...DEFAULT_KEPT_SECTIONS,
  'mcp:ra2yr',
  'tool:spawn_player',
  ...HOST_TOOL_SECTIONS,
]

/** One assembled prompt section, as the registry hands it over. */
export interface NamedSection {
  readonly name: string
}

/**
 * Keep only the named sections, preserving the assembly's order.
 * @param sections - assembled sections, ordered by the registry.
 * @param kept - exact section names this Agent may carry.
 * @returns the sections left in their original order.
 */
export function selectSections<S extends NamedSection>(
  sections: readonly S[],
  kept: readonly string[],
): S[] {
  const allowed = new Set(kept)
  return sections.filter(section => allowed.has(section.name))
}
