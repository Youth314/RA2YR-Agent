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
/** The repository containing this package when installed as a local link. */
export declare function packageRepositoryRoot(): string;
/**
 * Resolve the working directory used to start `scripts/run_mcp.py`.
 *
 * @param configured - `cwd` from the resolved plugin config; empty by default.
 * @param environment - `RA2YR_AGENT_ROOT`, when the operator set it.
 * @param args - child argv, used to detect the standard launcher.
 * @returns the first candidate that contains the launcher, or the first
 *   non-empty candidate when this is a custom command.
 */
export declare function resolveAgentRoot(configured: string, environment: string | undefined, args: readonly string[]): string;
