/**
 * Backwards-compatible entry for preset rows installed as `.../mcp`.
 *
 * The connection moved to the profile root; what a preset mounts now only
 * publishes tools. Older profiles keep working once they add the root row.
 *
 * @module dsh-ra2yr-agent/mcp
 */
export { apply, inject, name } from "./tools.js";
export { Config } from "./config.js";
export { readEnvelope } from "./notice.js";
