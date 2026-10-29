/**
 * Backwards-compatible entry for preset rows installed as `.../mcp`.
 *
 * The connection moved to the profile root; what a preset mounts now only
 * publishes tools. Older profiles keep working once they add the root row.
 *
 * @module dsh-ra2yr-agent/mcp
 */
export { apply, inject, name } from './tools.ts';
export { Config } from './config.ts';
export { readEnvelope } from './notice.ts';
export type { NoticeEnvelope } from './notice.ts';
export type { QueueEntry } from './bridge.ts';
