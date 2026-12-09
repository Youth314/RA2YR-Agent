/**
 * Which tools the single game preset may keep from its inherited surface.
 *
 * The preset mounts its own tool rows, but an agent also inherits every tool
 * registered at the profile root (CodeGraph, web, skills, subagent control,
 * image generation...). Restrictions filter that inherited surface by exact
 * name, so this list names the preset's own tools and its MCP namespace.
 *
 * @module dsh-ra2yr-agent/tool-mask
 */

/** Model-facing prefix of this server's tools. */
export const TOOL_PREFIX = 'mcp__ra2yr__'

/** Tools mounted inside the preset itself. */
export const PRESET_TOOL_NAMES: readonly string[] = [
  'read',
  'read_image',
  'write',
  'edit',
  'glob',
  'grep',
  'bash',
  'job_output',
  'job_list',
  'job_kill',
]

/**
 * Keep the preset's own tools and this server's namespace, drop the rest.
 * @param names - tools visible to the preset's parent scope.
 * @returns the exact allow list, sorted for a stable signature.
 */
export function maskAllow(names: readonly string[]): string[] {
  const mounted = new Set(PRESET_TOOL_NAMES)
  const allow = new Set<string>()
  for (const name of names) {
    if (mounted.has(name) || name.startsWith(TOOL_PREFIX)) allow.add(name)
  }
  return [...allow].sort()
}
