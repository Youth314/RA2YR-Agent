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
export declare const TOOL_PREFIX = "mcp__ra2yr__";
/** Tools mounted inside the preset itself. */
export declare const PRESET_TOOL_NAMES: readonly string[];
/**
 * Keep the preset's own tools and this server's namespace, drop the rest.
 * @param names - tools visible to the preset's parent scope.
 * @returns the exact allow list, sorted for a stable signature.
 */
export declare function maskAllow(names: readonly string[]): string[];
