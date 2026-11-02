/**
 * Structural validation for `config/game-runtime.local.json`.
 *
 * This mirrors only the shape rules the Python preparation step owns: types,
 * enumerations, ranges and unknown keys. It deliberately does NOT check that a
 * path exists, that an archive matches its pinned digest, or that two paths are
 * disjoint — `scripts/prepare_game.py` is authoritative for those, and copies
 * here would drift. Every rule below cites the Python function it mirrors.
 *
 * @module dsh-ra2yr-agent/config-validate
 */
/** One reason a draft cannot be saved; codes stay stable for the page. */
export interface ConfigIssue {
    path: string;
    code: string;
    severity: 'error' | 'warning';
    message: string;
}
/** Required top-level keys; preparation refuses a file without all of them. */
export declare const REQUIRED_KEYS: readonly ["source_dir", "target_dir", "spawner_archive", "map_file", "artifacts_dir", "windows_python"];
/** Optional top-level keys. */
export declare const OPTIONAL_KEYS: readonly ["display", "spawn", "maps_dir", "port", "seat", "instances", "instances_root", "cpu_affinity"];
/** Required keys of a whole-match document; `target_dir` lives in `instances`. */
export declare const MATCH_REQUIRED_KEYS: ("source_dir" | "spawner_archive" | "map_file" | "artifacts_dir" | "windows_python")[];
/**
 * Validate one candidate document.
 * @param value - parsed JSON the page wants to save.
 * @returns every issue found; an empty list means the shape is acceptable.
 */
export declare function validateConfig(value: unknown): ConfigIssue[];
/**
 * Serialize a validated document the way the file is stored.
 * @param value - the accepted document.
 * @returns UTF-8 text with two-space indentation and a trailing newline.
 */
export declare function renderConfig(value: Record<string, unknown>): string;
