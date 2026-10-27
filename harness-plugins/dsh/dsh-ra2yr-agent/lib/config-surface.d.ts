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
    ready: {
        /** Mirrors `runtime.instance.load_config`: object with an absolute `target_dir`. */
        configLoadable: boolean;
        /** Mirrors `runtime.instance.target_directory`: prepared directory plus launcher. */
        startReady: boolean;
    };
}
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
export declare function readStatus(configPath: string, origin: ConfigOrigin): ConfigStatus;
