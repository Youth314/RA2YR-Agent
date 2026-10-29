/**
 * Read-only view of the game runtime configuration, for the settings page.
 *
 * The page edits `config/game-runtime.local.json`; this module resolves which
 * file that is (an explicit environment override wins over the checkout
 * default) and reports what the machine actually has on disk. It performs no
 * validation of its own: the values that decide whether a game can be prepared
 * are owned by `scripts/prepare_game.py`, and duplicating them here would drift.
 *
 * @module dsh-ra2yr-agent/config-surface
 */
import { type PlayerColor } from './palette.ts';
/** Environment variable naming the config file; mirrors the Python runtime. */
export declare const CONFIG_ENV = "RA2YR_GAME_CONFIG";
/** Preparation record written into the target directory. */
export declare const MANIFEST_NAME = "game-runtime-manifest.json";
/** Launcher the preparation step produces. */
export declare const LAUNCHER_NAME = "gamemd-spawn-ra2yrcpp.exe";
/** Where the config path came from. */
export type ConfigOrigin = 'env' | 'default';
/** What the page shows about the preparation record. */
export interface ManifestSummary {
    path: string;
    exists: boolean;
    /** Object with a `files` array; the runtime loader's own requirement. */
    valid: boolean;
    targetDir: string | null;
    launcherExists: boolean;
    fileCount: number | null;
    error: string | null;
}
/** One seat directory of a whole-match configuration. */
export interface InstanceSummary {
    targetDir: string;
    /** Absent when the entry named no usable path. */
    manifest: ManifestSummary | null;
}
/** One status snapshot of the config file and the prepared instance. */
export interface ConfigStatus {
    path: string;
    origin: ConfigOrigin;
    exists: boolean;
    /** `sha256:<hex>` over the raw bytes; null when the file is missing. */
    revision: string | null;
    size: number | null;
    mtimeMs: number | null;
    /** Parsed document, or null when missing/unreadable. */
    content: Record<string, unknown> | null;
    parseError: string | null;
    /** Absent when the config names no usable `target_dir`. */
    manifest: ManifestSummary | null;
    /** Every seat directory the document names, with its preparation record. */
    instances: InstanceSummary[];
    /** Lobby colours the page offers for `spawn.color`. */
    palette: readonly PlayerColor[];
    ready: {
        /** Mirrors `runtime.instance.load_config`: object with an absolute `target_dir`. */
        configLoadable: boolean;
        /** Mirrors `runtime.instance.target_directory`: prepared directory plus launcher. */
        startReady: boolean;
    };
}
/**
 * Every seat directory the document names, in order.
 * @param content - parsed configuration document.
 * @returns the `instances` paths, or the single `target_dir`.
 */
export declare function targetDirectories(content: Record<string, unknown> | null): string[];
/** Human seats the document describes; one when the slot list is implicit. */
export declare function agentCount(content: Record<string, unknown> | null): number;
/** Checkout root of this bundle: `<repo>/harness-plugins/dsh/dsh-ra2yr-agent/lib` → `<repo>`. */
export declare function defaultRepoRoot(): string;
/**
 * Resolve the config file this checkout uses.
 * @param repoRoot - repository root containing `config/`.
 * @param env - environment to read the override from.
 * @returns absolute path and which source selected it.
 */
export declare function resolveConfigPath(repoRoot: string, env?: NodeJS.ProcessEnv): {
    path: string;
    origin: ConfigOrigin;
};
/**
 * Read one status snapshot.
 * @param configPath - absolute config path.
 * @param origin - which source selected that path.
 * @returns the page's read-only view; never throws for a missing or broken file.
 */
/** Starting positions a map declares, for the player-slot table. */
export interface MapSlots {
    /** How many slots the map can seat, agent included. */
    startingPoints: number;
    /** Waypoint indexes behind those slots, in spawn order. */
    waypoints: number[];
}
/**
 * Read the starting positions of a map file.
 * @param mapFile - path to the map's ini, missing or unreadable is not an error.
 * @returns declared slots; an unknown map yields zero slots so the page stays usable.
 */
export declare function readMapSlots(mapFile: string, sourceText?: string): MapSlots;
export declare function readStatus(configPath: string, origin: ConfigOrigin): ConfigStatus;
/** How the preparation step would run against the current target state. */
export type PrepareMode = 'create' | 'update' | 'blocked';
/** One save attempt refused because the file changed underneath the page. */
export declare class ConfigConflictError extends Error {
    readonly expected: string | null;
    readonly actual: string | null;
    constructor(expected: string | null, actual: string | null);
}
/** `sha256:<hex>` of a file's current bytes, or null when it does not exist. */
export declare function revisionOf(configPath: string): string | null;
/**
 * Replace the config file after proving nobody else changed it.
 * @param configPath - absolute config path.
 * @param baseRevision - revision the page started from; null means "absent".
 * @param content - the validated document.
 * @returns the revision now on disk and the one it replaced.
 * @throws ConfigConflictError when the file no longer matches `baseRevision`.
 */
export declare function saveConfig(configPath: string, baseRevision: string | null, content: Record<string, unknown>): {
    revision: string;
    previousRevision: string | null;
};
/**
 * Decide what the preparation step would do next.
 * @param content - the saved document.
 * @returns the mode and, when blocked, why.
 */
export declare function prepareMode(content: Record<string, unknown>): {
    mode: PrepareMode;
    reason: string | null;
};
