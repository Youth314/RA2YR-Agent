/** The two room roles and their standing instructions. */
import type { Agent } from '@deepseek-ai/dsh-agent';
import type { Context } from '@deepseek-ai/cordis';
import { type RoomRole } from './learning.ts';
/** Runtime-context slot; sits beside the approval policy's entry. */
export declare const ROLE_CONTEXT_NAME = "ra2yr:role";
/** Ascending position among runtime contexts. */
export declare const ROLE_CONTEXT_ORDER = 118;
/**
 * Register the standing role statement as required runtime context, so the
 * battle preset's section filtering cannot drop the host's maintenance rules.
 * @param ctx - profile-root plugin context owning the registration.
 * @param roleOf - role of one Agent, or undefined outside the two presets.
 * @param cwdOf - effective working directory of one Agent.
 */
export declare function registerRoleContext(ctx: Context, roleOf: (agent: Agent) => RoomRole | undefined, cwdOf: (agent: Agent) => string): void;
