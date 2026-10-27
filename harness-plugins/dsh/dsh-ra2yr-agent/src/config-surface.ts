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

import { createHash } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

/** Environment variable naming the config file; mirrors the Python runtime. */
export const CONFIG_ENV = 'RA2YR_GAME_CONFIG'

/** Preparation record written into the target directory. */
export const MANIFEST_NAME = 'game-runtime-manifest.json'

/** Launcher the preparation step produces. */
export const LAUNCHER_NAME = 'gamemd-spawn-ra2yrcpp.exe'

/** Where the config path came from. */
export type ConfigOrigin = 'env' | 'default'

/** What the page shows about the preparation record. */
export interface ManifestSummary {
  path: string
  exists: boolean
  /** Object with a `files` array; the runtime loader's own requirement. */
  valid: boolean
  targetDir: string | null
  launcherExists: boolean
  fileCount: number | null
  error: string | null
}

/** One status snapshot of the config file and the prepared instance. */
export interface ConfigStatus {
  path: string
  origin: ConfigOrigin
  exists: boolean
  /** `sha256:<hex>` over the raw bytes; null when the file is missing. */
  revision: string | null
  size: number | null
  mtimeMs: number | null
  /** Parsed document, or null when missing/unreadable. */
  content: Record<string, unknown> | null
  parseError: string | null
  /** Absent when the config names no usable `target_dir`. */
  manifest: ManifestSummary | null
  ready: {
    /** Mirrors `runtime.instance.load_config`: object with an absolute `target_dir`. */
    configLoadable: boolean
    /** Mirrors `runtime.instance.target_directory`: prepared directory plus launcher. */
    startReady: boolean
  }
}

/** Checkout root of this bundle: `<repo>/harness-plugins/dsh/dsh-ra2yr-agent/lib` → `<repo>`. */
export function defaultRepoRoot(): string {
  return fileURLToPath(new URL('../../../../', import.meta.url))
}

/**
 * Resolve the config file this checkout uses.
 * @param repoRoot - repository root containing `config/`.
 * @param env - environment to read the override from.
 * @returns absolute path and which source selected it.
 */
export function resolveConfigPath(
  repoRoot: string,
  env: NodeJS.ProcessEnv = process.env,
): { path: string, origin: ConfigOrigin } {
  const override = env[CONFIG_ENV]
  if (override !== undefined && override !== '') {
    return { path: override, origin: 'env' }
  }
  return { path: join(repoRoot, 'config', 'game-runtime.local.json'), origin: 'default' }
}

/** Parse the preparation record, reporting why it is unusable instead of throwing. */
function readManifest(targetDir: string): ManifestSummary {
  const path = join(targetDir, MANIFEST_NAME)
  let text: string
  try {
    text = readFileSync(path, 'utf8')
  } catch (error: unknown) {
    return {
      path, exists: false, valid: false, targetDir, launcherExists: false,
      fileCount: null, error: error instanceof Error ? error.message : String(error),
    }
  }
  let record: unknown
  try {
    record = JSON.parse(text)
  } catch (error: unknown) {
    return {
      path, exists: true, valid: false, targetDir, launcherExists: false,
      fileCount: null, error: error instanceof Error ? error.message : String(error),
    }
  }
  const files = (record as { files?: unknown } | null)?.files
  const valid = typeof record === 'object' && record !== null && Array.isArray(files)
  let launcherExists = false
  try {
    launcherExists = statSync(join(targetDir, LAUNCHER_NAME)).isFile()
  } catch {
    launcherExists = false
  }
  return {
    path,
    exists: true,
    valid,
    targetDir,
    launcherExists,
    fileCount: Array.isArray(files) ? files.length : null,
    error: valid ? null : 'preparation record has no files array',
  }
}

/**
 * Read one status snapshot.
 * @param configPath - absolute config path.
 * @param origin - which source selected that path.
 * @returns the page's read-only view; never throws for a missing or broken file.
 */
export function readStatus(configPath: string, origin: ConfigOrigin): ConfigStatus {
  let bytes: Buffer
  try {
    bytes = readFileSync(configPath)
  } catch (error: unknown) {
    return {
      path: configPath,
      origin,
      exists: false,
      revision: null,
      size: null,
      mtimeMs: null,
      content: null,
      parseError: error instanceof Error ? error.message : String(error),
      manifest: null,
      ready: { configLoadable: false, startReady: false },
    }
  }
  const revision = `sha256:${createHash('sha256').update(bytes).digest('hex')}`
  let mtimeMs: number | null = null
  try {
    mtimeMs = statSync(configPath).mtimeMs
  } catch {
    mtimeMs = null
  }
  let content: Record<string, unknown> | null = null
  let parseError: string | null = null
  try {
    const parsed: unknown = JSON.parse(bytes.toString('utf8'))
    if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
      content = parsed as Record<string, unknown>
    } else {
      parseError = 'configuration must be a JSON object'
    }
  } catch (error: unknown) {
    parseError = error instanceof Error ? error.message : String(error)
  }
  const targetDir = typeof content?.target_dir === 'string' ? content.target_dir : null
  // Same shape check as runtime.instance.load_config: object plus absolute target_dir.
  const configLoadable = content !== null && targetDir !== null && targetDir.startsWith('/')
  const manifest = configLoadable ? readManifest(targetDir) : null
  return {
    path: configPath,
    origin,
    exists: true,
    revision,
    size: bytes.byteLength,
    mtimeMs,
    content,
    parseError,
    manifest,
    ready: {
      configLoadable,
      startReady: manifest !== null && manifest.valid && manifest.launcherExists,
    },
  }
}
