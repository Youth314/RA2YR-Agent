/**
 * Withdraw system-prompt sections the game preset may not carry.
 *
 * Kept free of harness imports so the rule can be tested without a running
 * agent. Registered MCP instructions and tool guidance are prompt sections
 * contributed by their own rows, but unrelated plugins (CodeGraph, other MCP
 * servers, deliverable guidance) contribute sections too. Omitting an admitted
 * section would leave its instructions in the Session, so excluded active
 * sections are returned with empty text to withdraw them instead.
 *
 * @module dsh-ra2yr-agent/sections
 */

/** Section contributed by the harness itself. */
export const HARNESS_IDENTITY_SECTION = 'harness:identity'

/** Section contributed by a scoped persona row. */
export const PERSONA_PREFIX_SECTION = 'deployment:persona-prefix'

/** Section contributed by a scoped persona row. */
export const PERSONA_SUFFIX_SECTION = 'deployment:persona-suffix'

/**
 * Guidance sections owned by the tool rows the preset mounts. This static list
 * must stay aligned with the preset's `tool-registry-native` allow list: a new
 * model tool with guidance needs its section added here, and `tool:jobs`
 * covers `job_output`, `job_list` and `job_kill`.
 */
export const TOOL_SECTIONS: readonly string[] = [
  'tool:read',
  'tool:write',
  'tool:edit',
  'tool:glob',
  'tool:grep',
  'tool:bash',
  'tool:jobs',
  'tool:web_search',
  'tool:web_fetch',
]

/** Sections a game Agent keeps. */
export const DEFAULT_KEPT_SECTIONS: readonly string[] = [
  HARNESS_IDENTITY_SECTION,
  PERSONA_PREFIX_SECTION,
  PERSONA_SUFFIX_SECTION,
  'mcp:ra2yr',
  ...TOOL_SECTIONS,
]

/** One assembled prompt section, as the registry hands it over. */
export interface NamedSection {
  readonly name: string
  readonly text: string
  readonly retire?: boolean
  readonly complete?: boolean
}

/**
 * Keep the named sections and withdraw every other active section, preserving
 * the assembly's order and array length.
 *
 * A `retire` section carries a disposal notice and stays as-is; admission only
 * applies it to a name that was previously admitted. A `complete` section
 * stays as-is because assembly restores the captured complete section as the
 * sole prompt; the caller reports that boundary instead of removing it.
 * @param sections - assembled sections, ordered by the registry.
 * @param kept - exact section names this Agent may carry.
 * @returns every section in its original order; excluded active sections have empty text.
 */
export function selectSections<S extends NamedSection>(
  sections: readonly S[],
  kept: readonly string[],
): S[] {
  const allowed = new Set(kept)
  return sections.map(section => {
    if (allowed.has(section.name)) return section
    if (section.retire === true) return section
    if (section.complete === true) return section
    return { ...section, text: '' }
  })
}
