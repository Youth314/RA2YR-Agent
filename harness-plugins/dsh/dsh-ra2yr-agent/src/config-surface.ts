/**
 * Read-only view of the game runtime configuration, for the settings page.
 *
 * The page edits a config under RA2YR_AGENT_HOME/config unless an explicit
 * environment override selects a legacy file for reading. This module reports
 * what the machine actually has on disk. It performs no
 * validation of its own: the values that decide whether a game can be prepared
 * are owned by `scripts/prepare_game.py`, and duplicating them here would drift.
 *
 * @module dsh-ra2yr-agent/config-surface
 */

import { createHash, randomUUID } from 'node:crypto'
import { existsSync, lstatSync, mkdirSync, readFileSync, realpathSync, renameSync,
  statSync, unlinkSync, writeFileSync } from 'node:fs'
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'

import { renderConfig } from './config-validate.ts'
import type { PreparedState, PrepareSections } from './prepare-scope.ts'
import { type PlayerColor, PLAYER_COLORS } from './palette.ts'
import { SPAWN_SLOTS } from './spawn-fields.generated.ts'

/** Environment variable naming the config file; mirrors the Python runtime. */
export const CONFIG_ENV = 'RA2YR_GAME_CONFIG'

/** Runtime location variables that must survive the MCP parent's environment scrub. */
export function runtimeLocationEnv(env: NodeJS.ProcessEnv = process.env): Record<string, string> {
  return Object.fromEntries(['RA2YR_AGENT_HOME', CONFIG_ENV]
    .flatMap(key => env[key] === undefined ? [] : [[key, env[key]!]]))
}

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
  /** Preparation state the last run recorded, or null when it holds none. */
  prepare: PreparedState | null
  /** Whether the generated files still match the record; null when invalid. */
  generatedIntact: boolean | null
  error: string | null
}

/** One seat directory of a whole-match configuration. */
export interface InstanceSummary {
  targetDir: string
  /** Absent when the entry named no usable path. */
  manifest: ManifestSummary | null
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
  /** Every seat directory the document names, with its preparation record. */
  instances: InstanceSummary[]
  /** Lobby colours the page offers for `spawn.color`. */
  palette: readonly PlayerColor[]
  ready: {
    /** Mirrors `runtime.instance.load_config`: object with an absolute `target_dir`. */
    configLoadable: boolean
    /** Mirrors `runtime.instance.target_directory`: prepared directory plus launcher. */
    startReady: boolean
  }
}

/**
 * Every seat directory the document names, in order.
 * @param content - parsed configuration document.
 * @returns the `instances` paths, or the single `target_dir`.
 */
export function targetDirectories(content: Record<string, unknown> | null): string[] {
  if (content === null) return []
  const root = content.instances_root
  if (typeof root === 'string' && root !== '') {
    const base = root.replace(/\/+$/, '')
    return Array.from({ length: agentCount(content) }, (_unused, index) => `${base}/inst-${index + 1}`)
  }
  const instances = content.instances
  if (Array.isArray(instances)) {
    return instances
      .map(entry => (typeof entry === 'object' && entry !== null
        ? (entry as { target_dir?: unknown }).target_dir
        : undefined))
      .filter((path): path is string => typeof path === 'string')
  }
  return typeof content.target_dir === 'string' ? [content.target_dir] : []
}

/** Human seats the document describes; one when the slot list is implicit. */
export function agentCount(content: Record<string, unknown> | null): number {
  const spawn = content?.spawn
  if (typeof spawn !== 'object' || spawn === null) return 1
  const players = (spawn as { players?: unknown }).players
  if (!Array.isArray(players)) return 1
  return players.filter(entry => typeof entry === 'object' && entry !== null
    && ((entry as { type?: unknown }).type ?? 'computer') === 'agent').length
}

/** Checkout root of this bundle: `<repo>/harness-plugins/dsh/dsh-ra2yr-agent/lib` → `<repo>`. */
export function defaultRepoRoot(): string {
  return fileURLToPath(new URL('../../../../', import.meta.url))
}

/** A configuration location that cannot be used safely by the host. */
export class ConfigLocationError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ConfigLocationError'
  }
}

/** Resolve only explicitly configured native paths, never the user's home directory. */
export function resolveAgentHome(env: NodeJS.ProcessEnv = process.env): string {
  const home = env.RA2YR_AGENT_HOME
  if (home === undefined || home === '') {
    throw new ConfigLocationError('未配置 RA2YR_AGENT_HOME；请设置宿主原生绝对路径')
  }
  if (!isAbsolute(home) || home.includes('\0') || home.split(sep).includes('..')) {
    throw new ConfigLocationError('RA2YR_AGENT_HOME 必须是无 .. 的宿主原生绝对路径')
  }
  let ancestor = resolve(home)
  for (;;) {
    try {
      if (lstatSync(ancestor).isSymbolicLink()) {
        throw new ConfigLocationError('RA2YR_AGENT_HOME 路径不得包含符号链接')
      }
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    }
    const parent = dirname(ancestor)
    if (parent === ancestor) break
    ancestor = parent
  }
  return resolve(home)
}

/** Resolve the settings file; an explicit legacy override remains readable. */
export function resolveConfigPath(
  repoRoot: string,
  env: NodeJS.ProcessEnv = process.env,
): { path: string, origin: ConfigOrigin } {
  const override = env[CONFIG_ENV]
  if (override !== undefined && override !== '') {
    return { path: override, origin: 'env' }
  }
  const home = env.RA2YR_AGENT_HOME
  return {
    path: join(home === undefined || home === '' ? repoRoot : resolveAgentHome(env),
      'config', 'game-runtime.local.json'),
    origin: 'default',
  }
}

/** Project a missing path through its nearest existing ancestor without creating it. */
function realDestination(path: string): string {
  try {
    lstatSync(path)
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error
    return join(realDestination(dirname(path)), basename(path))
  }
  return realpathSync(path)
}

/** Whether a destination is strictly inside a directory, not a sibling prefix. */
function inside(root: string, path: string): boolean {
  const suffix = relative(root, path)
  return suffix !== '' && suffix !== '..' && !suffix.startsWith(`..${sep}`) && !isAbsolute(suffix)
}

/** Check both lexical and real ancestry before any host-side config/sidecar write. */
export function assertConfigWritable(
  configPath: string,
  repoRoot: string = defaultRepoRoot(),
  env: NodeJS.ProcessEnv = process.env,
): void {
  if (!isAbsolute(configPath) || configPath.includes('\0') || configPath.split(sep).includes('..')) {
    throw new ConfigLocationError('保存配置需要无 .. 的宿主原生绝对路径')
  }
  const path = resolve(configPath)
  const repository = resolve(repoRoot)
  const destination = realDestination(path)
  if (inside(repository, path) && inside(realDestination(repository), destination)) return
  const configRoot = join(resolveAgentHome(env), 'config')
  if (!inside(configRoot, path) || !inside(configRoot, destination)) {
    throw new ConfigLocationError('仓库外配置只能保存到 RA2YR_AGENT_HOME/config 内；旧显式路径仅可读取')
  }
}

/** Files the preparation generates; small enough to re-hash before trusting a record. */
const GENERATED_FILES = ['spawn.ini', 'spawnmap.ini', 'instance.json', 'ra2yrcpp.json'] as const

/** The settings page's state, when the record carries a complete one. */
function recordedPreparation(record: unknown): PreparedState | null {
  const state = (record as { prepare_state?: unknown } | null)?.prepare_state
  if (typeof state !== 'object' || state === null) return null
  const candidate = state as { fingerprint?: unknown, sections?: unknown }
  const sections = candidate.sections as Partial<PrepareSections> | null | undefined
  if (typeof candidate.fingerprint !== 'string'
      || typeof sections !== 'object' || sections === null) return null
  for (const key of ['map', 'spawn', 'display', 'runtime'] as const) {
    if (typeof sections[key] !== 'string') return null
  }
  return { fingerprint: candidate.fingerprint,
    sections: { map: sections.map!, spawn: sections.spawn!,
      display: sections.display!, runtime: sections.runtime! } }
}

/** Compare the generated files on disk with the hashes the record holds. */
function generatedFilesIntact(targetDir: string, files: unknown): boolean {
  if (!Array.isArray(files)) return false
  const recorded = new Map<string, unknown>()
  for (const entry of files) {
    if (typeof entry !== 'object' || entry === null) return false
    const name = (entry as { file?: unknown }).file
    if (typeof name === 'string') recorded.set(name, entry)
  }
  for (const name of GENERATED_FILES) {
    const entry = recorded.get(name) as { sha256?: unknown } | undefined
    if (entry === undefined || typeof entry.sha256 !== 'string') return false
    try {
      const digest = createHash('sha256').update(readFileSync(join(targetDir, name))).digest('hex')
      if (digest !== entry.sha256) return false
    } catch {
      return false
    }
  }
  return true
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
      fileCount: null, prepare: null, generatedIntact: null,
      error: error instanceof Error ? error.message : String(error),
    }
  }
  let record: unknown
  try {
    record = JSON.parse(text)
  } catch (error: unknown) {
    return {
      path, exists: true, valid: false, targetDir, launcherExists: false,
      fileCount: null, prepare: null, generatedIntact: null,
      error: error instanceof Error ? error.message : String(error),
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
    prepare: valid ? recordedPreparation(record) : null,
    generatedIntact: valid ? generatedFilesIntact(targetDir, files) : null,
    error: valid ? null : 'preparation record has no files array',
  }
}

/**
 * Read one status snapshot.
 * @param configPath - absolute config path.
 * @param origin - which source selected that path.
 * @returns the page's read-only view; never throws for a missing or broken file.
 */
/** Starting positions a map declares, for the player-slot table. */
export interface MapSlots {
  /** How many slots the map can seat, agent included. */
  startingPoints: number
  /** Waypoint indexes behind those slots, in spawn order. */
  waypoints: number[]
}

/**
 * Read the starting positions of a map file.
 * @param mapFile - path to the map's ini, missing or unreadable is not an error.
 * @returns declared slots; an unknown map yields zero slots so the page stays usable.
 */
export function readMapSlots(mapFile: string, sourceText?: string): MapSlots {
  let text: string
  try {
    if (sourceText === undefined) {
      const stat = statSync(mapFile)
      if (!stat.isFile() || stat.size > 4 * 1024 * 1024) return { startingPoints: 0, waypoints: [] }
    }
    text = sourceText ?? readFileSync(mapFile, 'latin1')
  } catch {
    return { startingPoints: 0, waypoints: [] }
  }
  let section = ''
  let declared = 0
  const defined = new Set<number>()
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (line === '' || line.startsWith(';')) continue
    if (line.startsWith('[') && line.endsWith(']')) {
      section = line.slice(1, -1).trim().toLowerCase()
      continue
    }
    const separator = line.indexOf('=')
    if (separator < 0) continue
    const key = line.slice(0, separator).trim()
    const value = line.slice(separator + 1).trim()
    if (key.toLowerCase() === 'numberstartingpoints') {
      const parsed = Number.parseInt(value, 10)
      declared = Number.isFinite(parsed) ? Math.min(SPAWN_SLOTS, parsed) : 0
    } else if (section === 'waypoints') {
      const parsed = Number.parseInt(key, 10)
      if (Number.isInteger(parsed) && parsed >= 0 && parsed < SPAWN_SLOTS) defined.add(parsed)
    }
  }
  if (declared <= 0) {
    declared = defined.size === 0 ? 0 : Math.max(...defined) + 1
  }
  const waypoints: number[] = []
  for (let index = 0; index < declared; index += 1) {
    if (defined.has(index)) waypoints.push(index)
  }
  return { startingPoints: waypoints.length, waypoints }
}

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
      instances: [],
      palette: PLAYER_COLORS,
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
  const directories = targetDirectories(content)
  // Same shape check as build-and-prepare: every seat needs an absolute path.
  const configLoadable = content !== null && directories.length > 0
    && directories.every(directory => directory.startsWith('/'))
  const instances: InstanceSummary[] = directories.map(directory => ({
    targetDir: directory,
    manifest: directory.startsWith('/') ? readManifest(directory) : null,
  }))
  const manifest = configLoadable ? readManifest(directories[0]!) : null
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
    instances,
    palette: PLAYER_COLORS,
    ready: {
      configLoadable,
      startReady: configLoadable && instances.length > 0
        && instances.every(instance => instance.manifest !== null
          && instance.manifest.valid && instance.manifest.launcherExists
          && instance.manifest.generatedIntact === true),
    },
  }
}

/** How the preparation step would run against the current target state. */
export type PrepareMode = 'create' | 'update' | 'blocked'

/** One save attempt refused because the file changed underneath the page. */
export class ConfigConflictError extends Error {
  readonly expected: string | null
  readonly actual: string | null

  constructor(expected: string | null, actual: string | null) {
    super('配置文件已被其他改动覆盖，请重新读取后再保存')
    this.name = 'ConfigConflictError'
    this.expected = expected
    this.actual = actual
  }
}

/** `sha256:<hex>` of a file's current bytes, or null when it does not exist. */
export function revisionOf(configPath: string): string | null {
  try {
    return `sha256:${createHash('sha256').update(readFileSync(configPath)).digest('hex')}`
  } catch {
    return null
  }
}

/**
 * Replace the config file after proving nobody else changed it.
 * @param configPath - absolute config path.
 * @param baseRevision - revision the page started from; null means "absent".
 * @param content - the validated document.
 * @returns the revision now on disk and the one it replaced.
 * @throws ConfigConflictError when the file no longer matches `baseRevision`.
 */
export function saveConfig(
  configPath: string,
  baseRevision: string | null,
  content: Record<string, unknown>,
  repoRoot: string = defaultRepoRoot(),
  env: NodeJS.ProcessEnv = process.env,
): { revision: string, previousRevision: string | null } {
  assertConfigWritable(configPath, repoRoot, env)
  const previousRevision = revisionOf(configPath)
  if (previousRevision !== baseRevision) throw new ConfigConflictError(baseRevision, previousRevision)
  const bytes = Buffer.from(renderConfig(content), 'utf8')
  mkdirSync(dirname(configPath), { recursive: true })
  assertConfigWritable(configPath, repoRoot, env)
  const temporary = `${configPath}.tmp-${randomUUID()}`
  writeFileSync(temporary, bytes, { flag: 'wx' })
  try {
    const currentRevision = revisionOf(configPath)
    if (currentRevision !== baseRevision) throw new ConfigConflictError(baseRevision, currentRevision)
    assertConfigWritable(configPath, repoRoot, env)
    renameSync(temporary, configPath)
  } finally {
    if (existsSync(temporary)) unlinkSync(temporary)
  }
  return {
    revision: `sha256:${createHash('sha256').update(bytes).digest('hex')}`,
    previousRevision,
  }
}

/**
 * Decide what the preparation step would do next.
 * @param content - the saved document.
 * @returns the mode and, when blocked, why.
 */
export function prepareMode(content: Record<string, unknown>): { mode: PrepareMode, reason: string | null } {
  const directories = targetDirectories(content)
  if (directories.length === 0) {
    return { mode: 'blocked', reason: '尚未填写目录' }
  }
  if (!directories.every(directory => directory.startsWith('/'))) {
    return { mode: 'blocked', reason: '目录必须全部是绝对路径' }
  }
  // An existing directory the preparation never produced cannot be taken over.
  const unprepared = directories.filter(directory =>
    existsSync(directory) && !existsSync(join(directory, MANIFEST_NAME)))
  if (unprepared.length > 0) {
    return { mode: 'blocked', reason: `目录已存在但不是已准备的游戏目录：${unprepared[0]}；`
      + '把它删除或改名后重试，准备不会接管别人的目录' }
  }
  const prepared = directories.filter(directory => existsSync(join(directory, MANIFEST_NAME)))
  if (prepared.length === directories.length) return { mode: 'update', reason: null }
  if (prepared.length === 0) return { mode: 'create', reason: null }
  // A pool mixes both: the preparation updates the recorded directories and
  // creates the missing ones in the same run.
  return { mode: 'update', reason: null }
}
