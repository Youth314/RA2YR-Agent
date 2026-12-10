/**
 * Locate the RA2YR-Agent checkout for the MCP child process.
 *
 * The bundle patch must not depend on the Host's current working directory:
 * DSH can be launched from any checkout. Prefer an explicit
 * `RA2YR_AGENT_ROOT`, then the configured `cwd`, then the repository that
 * contains this linked package.
 *
 * @module dsh-ra2yr-agent/repo-location
 */

import { existsSync, realpathSync } from 'node:fs'
import { dirname, isAbsolute, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

/** The repository containing this package when installed as a local link. */
export function packageRepositoryRoot(): string {
  const modulePath = realpathSync(fileURLToPath(import.meta.url))
  return resolve(dirname(modulePath), '../../../..')
}

/**
 * Resolve the working directory used to start `scripts/run_mcp.py`.
 *
 * @param configured - `cwd` from the resolved plugin config; empty by default.
 * @param environment - `RA2YR_AGENT_ROOT`, when the operator set it.
 * @param args - child argv, used to detect the standard launcher.
 * @returns the first candidate that contains the launcher, or the first
 *   non-empty candidate when this is a custom command.
 */
export function resolveAgentRoot(
  configured: string,
  environment: string | undefined,
  args: readonly string[],
): string {
  const usesLauncher = args.some(arg =>
    arg === 'scripts/run_mcp.py' || arg.endsWith('/scripts/run_mcp.py')
    || arg.endsWith('\\scripts\\run_mcp.py'))
  const candidates = [configured, environment, packageRepositoryRoot()]
    .filter((value): value is string => typeof value === 'string' && value.trim() !== '')

  if (!usesLauncher) return candidates[0] ?? process.cwd()

  for (const candidate of candidates) {
    if (isAbsolute(candidate) && existsSync(join(candidate, 'scripts', 'run_mcp.py'))) {
      return candidate
    }
  }
  throw new Error(
    'RA2YR MCP server cannot start: scripts/run_mcp.py was not found in '
    + `${candidates.join(', ') || 'any candidate'}. `
    + 'Set RA2YR_AGENT_ROOT to the RA2YR-Agent checkout or configure cwd explicitly.',
  )
}
