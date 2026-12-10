/**
 * View types shared by the match panel's host RPC and its browser section.
 *
 * This module is deliberately pure: the browser half imports it, so it must not
 * reach for Node built-ins, host-only modules, or any runtime state. The host
 * surface re-exports these types so existing imports keep working.
 *
 * @module dsh-ra2yr-agent/match-view
 */
export {};
