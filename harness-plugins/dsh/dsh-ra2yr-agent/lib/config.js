/**
 * Config for the RA2YR MCP bridge: one MCP server connection plus the delivery
 * policy that decides when its events reach the game agent.
 *
 * @module
 */
import z from '@deepseek-ai/schemastery';
/** `serverName` namespace used for model-facing tool names. */
const SERVER_NAME_PATTERN = /^[A-Za-z0-9_-]{1,32}$/;
/** Default cap on queued events before the bridge forces a delivery. */
const DEFAULT_MAX_PENDING = 32;
/** Timeout for individual MCP tool calls, matching the stock bridge. */
// A cold start launches every seat and waits for each service port; a
// multi-seat launch legitimately takes longer than a minute.
const DEFAULT_TOOL_CALL_TIMEOUT_MS = 180_000;
/** Bound the initial MCP handshake so a dead child cannot stall the Host. */
const DEFAULT_STARTUP_TIMEOUT_MS = 15_000;
/** Schema with the defaults the loader applies before `apply` runs. */
export const Config = z.object({
    transport: z.union(['stdio', 'streamable-http']).default('stdio'),
    serverName: z.string().required().pattern(SERVER_NAME_PATTERN),
    command: z.string().default(''),
    args: z.array(String).default([]),
    env: z.dict(String).default({}),
    cwd: z.string().default(''),
    url: z.string().default(''),
    headers: z.dict(String).default({}),
    toolCallTimeoutMs: z.number().default(DEFAULT_TOOL_CALL_TIMEOUT_MS),
    startupTimeoutMs: z.number().default(DEFAULT_STARTUP_TIMEOUT_MS),
    failOnStartupError: z.boolean().default(false),
    maxPending: z.number().step(1).min(1).default(DEFAULT_MAX_PENDING),
    targetSession: z.string().default(''),
    tools: z.array(String).default([]),
});
