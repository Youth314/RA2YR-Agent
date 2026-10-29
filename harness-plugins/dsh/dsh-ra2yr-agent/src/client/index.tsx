/**
 * Settings page for the game runtime configuration.
 *
 * The page reads a snapshot through DSH's authenticated `/api` bridge, edits a
 * local copy of the document, and posts it back with the revision it started
 * from, so a file changed by someone else is refused instead of overwritten.
 * Preparation is a separate step: saving a file must not start a multi-gigabyte
 * directory rewrite.
 *
 * Controls follow the DSH primitives so the page matches the surrounding
 * settings surface. Values the file leaves out are shown as the effective
 * default via the placeholder, and toggles show the effective state, writing an
 * explicit value only once touched.
 *
 * @module dsh-ra2yr-agent/client
 */

import { Button, Checkbox, IconChevronDownOutlineRegular, Input, Menu } from '@deepseek-ai/dsh-client-ui-primitives'
import { type ReactNode, useCallback, useEffect, useState } from 'react'
import { MapSelector } from './map-selector'
import { PrepareProgressView } from './prepare-progress'
import type { PrepareProgress } from '../prepare-progress'
import { fitSlotsToMap, slotsMatchMap } from '../slot-map'

import {
  COLORS, COUNTRIES, SLOT_KINDS, SPAWN_FIELDS, SPAWN_SLOTS, TEAMS,
} from '../spawn-fields.generated'

/** Endpoints the host registers. */
const STATUS_METHOD = 'ra2yr-config/status'
const SAVE_METHOD = 'ra2yr-config/save'
const PREPARE_METHOD = 'ra2yr-config/prepare'
const STATE_METHOD = 'ra2yr-mode/state'
const GRANT_METHOD = 'ra2yr-mode/grant'
const PREPARE_STATUS_METHOD = 'ra2yr-config/prepare-status'
const MAP_METHOD = 'ra2yr-config/map'

/** Section identity shown in the settings navigation. */
const SECTION_ID = 'ra2yr-config'

/** Form tabs; the JSON view bypasses them and shows the whole document. */
const FORM_TABS: ReadonlyArray<readonly [TabId, string]> = [
  ['match', '对局'], ['map', '地图'], ['display', '显示'],
]

type TabId = 'match' | 'map' | 'display'

/** Path fields; editable, but only a re-prepared directory picks them up. */
const PATH_FIELDS: Array<[string, string]> = [
  ['source_dir', '游戏源目录'],
  ['target_dir', '准备目标目录'],
  ['spawner_archive', '出生程序归档'],
  ['artifacts_dir', '引擎产物目录'],
  ['windows_python', 'Windows Python'],
]

/** Schema defaults, shown while a field is unset. */
const SPAWN_DEFAULTS: Record<string, number | boolean | string> = Object.fromEntries(
  SPAWN_FIELDS.map(field => [field.name, field.default]),
)

/** Integer fields rendered as a slider plus an exact box. */
const SPAWN_SLIDERS: Array<[string, string, number, number, number, number?]> = SPAWN_FIELDS
  .filter(field => field.widget === 'slider')
  .map((field): [string, string, number, number, number, number?] => {
    const base: [string, string, number, number, number] = [
      field.name, field.label, Number(field.default), field.low ?? 0, field.high ?? 0,
    ]
    return field.step === undefined ? base : [base[0], base[1], base[2], base[3], base[4], field.step]
  })

/** Integer fields the basic view folds away. */
const SPAWN_ADVANCED_INTS: Array<[string, string, number, number]> = SPAWN_FIELDS
  .filter(field => field.advanced && field.kind === 'int')
  .map(field => [field.name, field.label, field.low ?? 0, field.high ?? 0])

/** Switches, with their effective defaults. */
const SPAWN_BOOLS: Array<[string, string, boolean]> = SPAWN_FIELDS
  .filter(field => field.kind === 'bool')
  .map(field => [field.name, field.label, field.default === true])

/** Starting positions the configured map declares. */
interface MapSlots {
  startingPoints: number
  waypoints: number[]
}

/** Rows the slot table always shows; the map decides how many are usable. */
const SLOT_ROWS = SPAWN_SLOTS

const COUNTRY_NAMES = COUNTRIES
const COLOR_NAMES = COLORS
const TEAM_NAMES = TEAMS

/** One lobby colour the host reports in the status payload. */
interface PlayerColor {
  index: number
  name: string
  scheme: number
}

/** One row of the slot table. */
interface PlayerSlot {
  type: 'agent' | 'computer' | 'empty'
  country: number
  color: number
  team: number
  start: number
  difficulty: number
  /** In-game name; empty means the preparation step derives one. */
  name?: string
}

/** One seat directory of a whole-match configuration. */
interface MatchInstance {
  target_dir?: string | undefined
  port?: number | undefined
}

/** Base service port; seat `i` defaults to `PORT_BASE + i`. */
const PORT_BASE = 14521

/** Text input matching the pickers, used inside table cells. */
const cellInput: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box', padding: '4px 6px', fontSize: 13,
  borderRadius: 6, border: '1px solid rgba(128,128,128,0.35)', background: 'transparent',
  color: 'inherit',
}

/** A fresh row for one table position. */
function emptySlot(index: number): PlayerSlot {
  return {
    type: index === 0 ? 'agent' : 'empty',
    country: 1, color: index, team: 0, start: index, difficulty: 1,
  }
}

/** Colours for the computer rows, skipping the one the agent took. */
function freeColors(human: number, count: number): number[] {
  const colors: number[] = []
  for (let color = 0; color < 8 && colors.length < count; color += 1) {
    if (color !== human) colors.push(color)
  }
  return colors
}

/** Read the table rows, synthesizing them from the flat fields when absent. */
function slotsOf(spawn: Record<string, unknown>, count: number): PlayerSlot[] {
  const stored = Array.isArray(spawn.players) ? spawn.players as Partial<PlayerSlot>[] : null
  if (stored === null) {
    const fallback = (name: string): number => Number(SPAWN_DEFAULTS[name] ?? 0)
    const color = typeof spawn.color === 'number' ? spawn.color : fallback('color')
    const ais = typeof spawn.ai_players === 'number' ? spawn.ai_players : fallback('ai_players')
    const difficulty = typeof spawn.ai_difficulty === 'number'
      ? spawn.ai_difficulty
      : fallback('ai_difficulty')
    const colors = freeColors(color, SLOT_ROWS)
    return Array.from({ length: count }, (_unused, index) => {
      if (index === 0) return { ...emptySlot(0), country: 1, color }
      if (index <= ais) {
        return {
          ...emptySlot(index), type: 'computer' as const,
          color: colors[index - 1] ?? index, difficulty,
        }
      }
      return { ...emptySlot(index), color: colors[index - 1] ?? index }
    })
  }
  return Array.from({ length: count }, (_unused, index) => ({
    ...emptySlot(index), ...(stored[index] ?? {}),
  }))
}

/** The kind id a stored slot currently reads as. */
function kindOf(slot: PlayerSlot): string {
  const match = SLOT_KINDS.find(kind => kind.type === slot.type
    && (slot.type !== 'computer' || kind.difficulty === slot.difficulty))
  return match?.id ?? 'empty'
}

/** A dropdown that matches the surrounding DSH controls. */
function Picker({
  value, label, options, disabled, onChange,
}: {
  value: string
  label: string
  options: ReadonlyArray<{ id: string; label: string }>
  disabled?: boolean
  onChange: (id: string) => void
}): ReactNode {
  const [open, setOpen] = useState(false)
  return (
    <Menu
      open={open}
      onClose={() => { setOpen(false) }}
      anchor={(
        <Button
          variant="ghost"
          size="sm"
          disabled={disabled}
          onClick={() => { setOpen(next => !next) }}
        >
          {label}
          <IconChevronDownOutlineRegular />
        </Button>
      )}
      items={options.map(option => ({ id: option.id, label: option.label }))}
      selectedId={value}
      onSelect={(id) => { onChange(id); setOpen(false) }}
      dense
      compact
      portal
    />
  )
}

/** Slot table: one row per seat, greyed out past what the map can hold. */
function PlayerSlotsEditor({
  slots, mapSlots, onChange,
}: {
  slots: PlayerSlot[]
  mapSlots: MapSlots | null
  onChange: (slots: PlayerSlot[]) => void
}): ReactNode {
  const usable = mapSlots === null || mapSlots.startingPoints === 0
    ? SLOT_ROWS
    : Math.min(SLOT_ROWS, mapSlots.startingPoints)
  const positions = mapSlots !== null && mapSlots.waypoints.length > 0
    ? mapSlots.waypoints
    : Array.from({ length: SLOT_ROWS }, (_unused, index) => index)
  const update = (index: number, patch: Partial<PlayerSlot>): void => {
    onChange(slots.map((slot, position) => (position === index ? { ...slot, ...patch } : slot)))
  }
  const cell = { padding: '4px 6px', textAlign: 'left' as const, verticalAlign: 'middle' as const }
  const head = { ...cell, fontWeight: 500, opacity: 0.7 }

  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
      <thead>
        <tr>
          {['位置', '类型', '名字', '国家', '颜色', '队伍', '起始点'].map(label => (
            <th key={label} style={head}>{label}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {slots.map((slot, index) => {
          const enabled = index < usable
          const kind = kindOf(slot)
          const idle = kind === 'empty'
          const blocked = idle || !enabled
          const takenColors = new Set(slots
            .filter((other, position) => position !== index && other.type !== 'empty')
            .map(other => other.color))
          const takenStarts = new Set(slots
            .filter((other, position) => position !== index && other.type !== 'empty')
            .map(other => other.start))
          const colorOptions = COLOR_NAMES
            .map((label, value) => ({ id: String(value), label }))
            .filter(option => !takenColors.has(Number(option.id)) || Number(option.id) === slot.color)
          const startOptions = positions
            .map(position => ({ id: String(position), label: `${position + 1} 号位` }))
            .filter(option => !takenStarts.has(Number(option.id)) || Number(option.id) === slot.start)
          return (
            <tr key={index} style={{ opacity: enabled ? 1 : 0.4 }}>
              <td style={cell}>{index + 1}</td>
              <td style={cell}>
                <Picker
                  value={kind}
                  label={SLOT_KINDS.find(option => option.id === kind)?.label ?? '空'}
                  options={SLOT_KINDS}
                  disabled={!enabled}
                  onChange={(id) => {
                    const next = SLOT_KINDS.find(option => option.id === id) ?? SLOT_KINDS[4]!
                    update(index, { type: next.type, difficulty: next.difficulty })
                  }}
                />
              </td>
              <td style={cell}>
                {kind === 'agent'
                  ? (
                      <input
                        value={slot.name ?? ''}
                        placeholder={`玩家 ${index + 1}`}
                        maxLength={39}
                        onChange={event => { update(index, { name: event.target.value }) }}
                        style={cellInput}
                      />
                    )
                  : '—'}
              </td>
              <td style={cell}>
                <Picker
                  value={String(slot.country)}
                  label={COUNTRY_NAMES[slot.country] ?? '—'}
                  options={COUNTRY_NAMES.map((label, value) => ({ id: String(value), label }))}
                  disabled={blocked}
                  onChange={value => { update(index, { country: Number(value) }) }}
                />
              </td>
              <td style={cell}>
                <Picker
                  value={String(slot.color)}
                  label={COLOR_NAMES[slot.color] ?? '—'}
                  options={colorOptions}
                  disabled={blocked}
                  onChange={value => { update(index, { color: Number(value) }) }}
                />
              </td>
              <td style={cell}>
                <Picker
                  value={String(slot.team)}
                  label={TEAM_NAMES[slot.team] ?? '—'}
                  options={TEAM_NAMES.map((label, value) => ({ id: String(value), label }))}
                  disabled={blocked}
                  onChange={value => { update(index, { team: Number(value) }) }}
                />
              </td>
              <td style={cell}>
                <Picker
                  value={String(slot.start)}
                  label={`${slot.start + 1} 号位`}
                  options={startOptions}
                  disabled={blocked}
                  onChange={value => { update(index, { start: Number(value) }) }}
                />
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

/**
 * The seat directories of a whole-match configuration.
 *
 * One row per agent slot, in seat order: the row index is the seat number the
 * preparation step writes into each directory.
 */
function MatchInstancesEditor({
  instances, prepared, onEdit,
}: {
  instances: MatchInstance[]
  prepared: Array<{ targetDir: string, manifest: ManifestSummary | null }>
  onEdit: (index: number, patch: Partial<MatchInstance>) => void
}): ReactNode {
  const cell = { padding: '4px 6px', textAlign: 'left' as const, verticalAlign: 'middle' as const }
  const head = { ...cell, fontWeight: 500, opacity: 0.7 }
  return (
    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
      <thead>
        <tr>
          {['席位', '目录', '服务端口', '准备状态'].map(label => (
            <th key={label} style={head}>{label}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {instances.map((instance, index) => (
          <tr key={index}>
            <td style={cell}>{index + 1}</td>
            <td style={cell}>
              <input
                value={instance.target_dir ?? ''}
                placeholder="/mnt/d/Games/ra2yr-instances/inst-a"
                onChange={event => { onEdit(index, { target_dir: event.target.value }) }}
                style={cellInput}
              />
            </td>
            <td style={cell}>
              <input
                value={instance.port === undefined ? '' : String(instance.port)}
                placeholder={String(PORT_BASE + index)}
                onChange={(event) => {
                  const raw = event.target.value.trim()
                  onEdit(index, { port: raw === '' ? undefined : Number(raw) })
                }}
                style={{ ...cellInput, width: 90 }}
              />
            </td>
            <td style={cell}>
              {prepared[index] === undefined
                ? '—'
                : prepared[index].manifest === null
                  ? '未准备'
                  : prepared[index].manifest.valid ? '已准备' : '记录无效'}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** cnc-ddraw integer fields with defaults and limits. */
const DISPLAY_INTS: Array<[string, string, number, number, number]> = [
  ['width', '渲染宽度', 1280, 640, 8192],
  ['height', '渲染高度', 720, 480, 8192],
  ['window_width', '窗口宽度', 1280, 320, 8192],
  ['window_height', '窗口高度', 720, 320, 8192],
]

/** cnc-ddraw switches. */
const DISPLAY_BOOLS: Array<[string, string]> = [
  ['windowed', '窗口化'],
  ['border', '窗口边框'],
  ['resizable', '可缩放'],
]

/** One prepared directory's record, as the host reports it. */
interface ManifestSummary {
  path: string
  exists: boolean
  valid: boolean
  targetDir: string | null
  launcherExists: boolean
  fileCount: number | null
  error: string | null
}

/** What the host reports; mirrors `config-surface.ts`. */
interface ConfigStatus {
  path: string
  origin: 'env' | 'default'
  exists: boolean
  revision: string | null
  size: number | null
  mtimeMs: number | null
  content: Record<string, unknown> | null
  parseError: string | null
  manifest: ManifestSummary | null
  instances: Array<{ targetDir: string, manifest: ManifestSummary | null }>
  ready: { configLoadable: boolean, startReady: boolean }
  palette: PlayerColor[]
}

/** The session-projection slice holding each session's composed preset. */
interface SessionsFace {
  list: {
    getSnapshot(): { byId: Record<string, { projectionValues?: Record<string, unknown> } | undefined> }
    subscribe(listener: () => void): () => void
  }
}

/** One Agent's mode, as the in-session button sees it. */
interface ModeState {
  live: boolean
  status: string
  review: boolean
}

/** One refused field from the host validator. */
interface ConfigIssue {
  path: string
  code: string
  severity: 'error' | 'warning'
  message: string
}

/** Polled view of the preparation job. */
interface PrepareSnapshot {
  state: 'idle' | 'running' | 'succeeded' | 'failed' | 'timeout'
  startedAt: number | null
  finishedAt: number | null
  durationMs: number | null
  exitCode: number | null
  stdout: string
  stderr: string
  message: string | null
  progress?: PrepareProgress
}

/** Saved revision plus what the preparation step would do next. */
interface SaveValue {
  revision: string
  previousRevision: string | null
  prepare: { mode: 'create' | 'update' | 'blocked', reason: string | null }
  issues: ConfigIssue[]
}

/** Result envelope carried inside every reply. */
type Reply<T> =
  | { ok: true, value: T }
  | { ok: false, error: { code: string, message: string, details?: { issues?: ConfigIssue[] } } }

/** Client-side Connection RPC face; transport and auth belong to DSH. */
export interface ClientRpc {
  call(channel: string, endpoint: string, payload: unknown, signal?: AbortSignal): Promise<Reply<unknown>>
}

/** Cordis services this browser half needs. */
export const inject = ['slots', 'connection', 'sessions']

/** Component props injected by the slot registration. */
interface ConfigSectionProps {
  rpc: ClientRpc
}

type Draft = Record<string, unknown>

/** Read a nested object without trusting its shape. */
function group(source: Draft, key: string): Draft {
  const value = source[key]
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Draft : {}
}

/**
 * Effective default for one display field. The window size falls back to the
 * render size, so its placeholder has to follow `width`/`height` rather than a
 * fixed pair of numbers.
 * @param key - display field name.
 * @param display - current display block.
 * @param fallback - the schema default for this field.
 * @returns the value the preparation step would use when the field is unset.
 */
function displayDefault(key: string, display: Draft, fallback: number): number {
  const source = key === 'window_width' ? 'width' : key === 'window_height' ? 'height' : null
  if (source === null) return fallback
  const value = display[source]
  return typeof value === 'number' ? value : fallback
}

/** Cut a revision hash down to something a person can compare by eye. */
function shortRevision(revision: string | null): string {
  if (revision === null) return '—'
  return revision.length > 19 ? `${revision.slice(0, 19)}…` : revision
}

/** One `label: value` row. */
function Row({ label, value }: { label: string, value: string }) {
  return (
    <div style={{ display: 'flex', gap: 12, padding: '2px 0', alignItems: 'baseline' }}>
      <span style={{ minWidth: 104, opacity: 0.6, flex: '0 0 auto' }}>{label}</span>
      <span style={{ wordBreak: 'break-all', fontSize: 12 }}>{value}</span>
    </div>
  )
}

/** One labelled text or number field built from the primitive input. */
function Field({ label, value, placeholder, numeric, onChange }: {
  label: string
  value: string
  placeholder?: string
  numeric?: boolean
  onChange: (raw: string) => void
}) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, flex: '1 1 200px', minWidth: 180 }}>
      <span style={{ fontSize: 12, opacity: 0.65 }}>{label}</span>
      <Input
        type={numeric === true ? 'number' : 'text'}
        value={value}
        {...placeholder === undefined ? {} : { placeholder }}
        onChange={(event) => { onChange(event.target.value) }}
        style={{ width: '100%' }}
      />
    </label>
  )
}

/** A ranged field: slider for the common range, exact box for the rest. */
function SliderField({ label, value, fallback, min, max, step = 1, onChange }: {
  label: string
  value: string
  fallback: number
  min: number
  max: number
  step?: number
  onChange: (raw: string) => void
}) {
  const parsed = value.trim() === '' ? fallback : Number(value)
  const current = Number.isFinite(parsed) ? parsed : fallback
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 4, flex: '1 1 280px', minWidth: 240 }}>
      <span style={{ fontSize: 12, opacity: 0.65 }}>{label}</span>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <input
          type="range"
          min={min}
          max={max}
          step={step}
          value={current}
          onChange={(event) => { onChange(event.target.value) }}
          style={{ flex: 1, accentColor: '#3b82f6' }}
        />
        <Input
          type="number"
          step={step}
          value={value}
          placeholder={String(fallback)}
          onChange={(event) => { onChange(event.target.value) }}
          style={{ width: 92 }}
        />
      </div>
    </label>
  )
}

/** A titled block that keeps related controls together. */
function Panel({ title, hint, children }: {
  title: string
  hint?: string
  children: ReactNode
}) {
  return (
    <section style={{
      border: '1px solid rgba(128,128,128,0.25)', borderRadius: 10,
      padding: '12px 14px', display: 'flex', flexDirection: 'column', gap: 10,
    }}>
      <h3 style={{ margin: 0, fontSize: 13, fontWeight: 600 }}>{title}</h3>
      {hint === undefined ? null : <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>{hint}</p>}
      {children}
    </section>
  )
}

/**
 * The configuration card.
 * @param props - injected RPC face.
 * @returns the card, or a status line while loading or after a failure.
 */
function ConfigSection({ rpc }: ConfigSectionProps) {
  const [status, setStatus] = useState<ConfigStatus | null>(null)
  const [mapSlots, setMapSlots] = useState<MapSlots | null>(null)
  const [content, setContent] = useState<Draft>({})
  const [draft, setDraft] = useState('')
  const [advanced, setAdvanced] = useState(false)
  const [showJson, setShowJson] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [issues, setIssues] = useState<ConfigIssue[]>([])
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<PrepareSnapshot | null>(null)
  const [showStatus, setShowStatus] = useState(false)
  const [tab, setTab] = useState<TabId>('match')

  const adopt = useCallback((next: ConfigStatus) => {
    setStatus(next)
    setContent(next.content ?? {})
    setDraft(next.content === null ? '' : `${JSON.stringify(next.content, null, 2)}\n`)
    setIssues([])
  }, [])

  const load = useCallback(async () => {
    setBusy(true)
    try {
      const result = await rpc.call('/api', STATUS_METHOD, {})
      if (!result?.ok) throw new Error(result?.error?.message ?? '配置读取失败')
      adopt(result.value as ConfigStatus)
      setError(null)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [adopt, rpc])

  useEffect(() => { void load() }, [load])

  const mapPath = typeof content.map_file === 'string' ? content.map_file : ''
  useEffect(() => {
    let active = true
    setMapSlots(null)
    if (mapPath === '') return undefined
    const timer = setTimeout(() => {
      void rpc.call('/api', MAP_METHOD, { path: mapPath }).then((result) => {
        if (active && result.ok) setMapSlots(result.value as MapSlots)
      }).catch(() => {
        // Without the map the table falls back to eight slots.
      })
    }, 250)
    return () => { active = false; clearTimeout(timer) }
  }, [rpc, mapPath])

  // Preparation is a background job: poll while it runs and refresh the status
  // once it settles, since the prepared directory is what the status describes.
  useEffect(() => {
    if (job?.state !== 'running') return undefined
    let active = true
    let polling = false
    const timer = setInterval(() => {
      if (polling) return
      polling = true
      void rpc.call('/api', PREPARE_STATUS_METHOD, {}).then((result) => {
        if (!active || !result?.ok) return
        const next = result.value as PrepareSnapshot
        setJob(next)
        if (next.state !== 'running') void load()
      }).catch(() => {
        // Retain the last real snapshot; a transient poll failure must not invent progress.
      }).finally(() => { polling = false })
    }, 500)
    return () => { active = false; clearInterval(timer) }
  }, [job?.state, load, rpc])

  // Keep the JSON view in step with the form; typing there does not touch
  // `content` until it is parsed again on save or on leaving the view.
  useEffect(() => {
    setDraft(`${JSON.stringify(content, null, 2)}\n`)
  }, [content])

  /** Set or delete one nested key, cloning only the path being changed. */
  const setAt = (path: string[], value: unknown) => {
    setContent((previous) => {
      const next = structuredClone(previous) as Draft
      let cursor = next
      for (const key of path.slice(0, -1)) {
        const child = cursor[key]
        if (typeof child !== 'object' || child === null || Array.isArray(child)) cursor[key] = {}
        cursor = cursor[key] as Draft
      }
      const last = path[path.length - 1] ?? ''
      if (value === undefined) delete cursor[last]
      else cursor[last] = value
      return next
    })
  }

  const writeSlots = (next: PlayerSlot[]) => {
    const rows = next.map(slot => ({ ...slot }))
    // Trailing empty rows carry no information; a middle one keeps the table stable.
    while (rows.length > 1 && rows[rows.length - 1]!.type === 'empty') rows.pop()
    rows[0] = { ...rows[0]!, type: 'agent' }
    setAt(['spawn', 'players'], rows)
    // The slot list supersedes these three flat fields.
    for (const key of ['color', 'ai_players', 'ai_difficulty']) setAt(['spawn', key], undefined)
  }

  const numberAt = (path: string[], raw: string) => {
    if (raw.trim() === '') {
      setAt(path, undefined)
      return
    }
    const parsed = Number(raw)
    // An unparseable entry is kept verbatim so the host validator reports it
    // instead of the form silently dropping the edit.
    setAt(path, Number.isFinite(parsed) ? parsed : raw)
  }

  /** Leave the JSON view without losing edits: parse it back into the form. */
  const toggleJsonView = () => {
    if (showJson) {
      try {
        const parsed: unknown = JSON.parse(draft)
        if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return
        setContent(parsed as Draft)
      } catch {
        // A draft that does not parse stays in the JSON view untouched.
        return
      }
    }
    setShowJson(value => !value)
  }

  const switchBackend = (backend: string) => {
    setContent((previous) => {
      const next = structuredClone(previous) as Draft
      next.display = backend === 'source' ? { backend } : { ...group(previous, 'display'), backend }
      return next
    })
  }

  const prepare = useCallback(async () => {
    if (status === null) return
    if (!window.confirm('准备会按配置重写对应的游戏目录，并要求游戏已关闭。继续？')) return
    setBusy(true)
    setNotice(null)
    try {
      const result = await rpc.call('/api', PREPARE_METHOD, {})
      if (!result?.ok) {
        setError(result?.error?.message ?? '无法开始准备')
        return
      }
      const value = result.value as {
        accepted: boolean, skipped?: boolean, mode: string, scope?: string, job?: PrepareSnapshot
      }
      setError(null)
      if (value.skipped === true) {
        setNotice('配置与地图都没变，已跳过准备')
        return
      }
      setJob(value.job ?? null)
      if (!value.accepted) {
        setNotice('已有准备任务在运行')
        return
      }
      setNotice(value.scope === 'spawn'
        ? '只有对局设置变了，正在重写 spawn.ini'
        : `已开始准备（${value.mode}）`)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [rpc, status])

  const save = useCallback(async () => {
    if (status === null) return
    setBusy(true)
    setNotice(null)
    setIssues([])
    try {
      let payload: Draft = content
      if (showJson) {
        try {
          const parsed: unknown = JSON.parse(draft)
          if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
            setError('草稿必须是 JSON 对象')
            return
          }
          payload = parsed as Draft
        } catch (cause: unknown) {
          setError(`草稿不是合法 JSON：${cause instanceof Error ? cause.message : String(cause)}`)
          return
        }
      }
      const result = await rpc.call('/api', SAVE_METHOD, { content: payload, baseRevision: status.revision })
      if (!result?.ok) {
        setError(result?.error?.message ?? '保存失败')
        setIssues(result?.error?.details?.issues ?? [])
        return
      }
      const value = result.value as SaveValue
      setError(null)
      const mode = value.prepare.reason === null ? value.prepare.mode : `${value.prepare.mode}：${value.prepare.reason}`
      setNotice(`已保存，修订 ${shortRevision(value.revision)}；准备模式 ${mode}`)
      // Re-read instead of trusting the draft: serialization changes the bytes.
      await load()
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [content, draft, load, rpc, showJson, status])

  const spawn = group(content, 'spawn')
  const playerRows = slotsOf(spawn, SLOT_ROWS)
  const instances = Array.isArray(content.instances)
    ? content.instances as MatchInstance[]
    : null
  const poolRoot = typeof content.instances_root === 'string' ? content.instances_root : null
  const agentRows = playerRows.filter(slot => slot.type === 'agent')

  /** Edit one seat directory, extending the list when the row is new. */
  const writeInstance = (index: number, patch: Partial<MatchInstance>) => {
    const next = (instances ?? []).map(item => ({ ...item }))
    while (next.length <= index) next.push({})
    next[index] = { ...next[index], ...patch }
    setAt(['instances'], next)
  }

  /** Use a directory pool: seat i is `<root>/inst-<i+1>`, derived from the slot table. */
  const enablePool = () => {
    const current = typeof content.target_dir === 'string' ? content.target_dir : ''
    // Guess the pool from the current directory's parent; the user can edit it.
    const guess = current === '' ? '' : current.replace(/\/[^/]+\/?$/, '')
    setAt(['instances_root'], guess)
    for (const key of ['target_dir', 'seat', 'instances']) setAt([key], undefined)
  }

  const disablePool = () => { setAt(['instances_root'], undefined) }

  /** Turn this single-instance document into a whole-match one. */
  const enableMatch = () => {
    const current = typeof content.target_dir === 'string' ? content.target_dir : ''
    // One directory per agent: the first reuses the single-instance path, the
    // rest start empty so the count already matches the slot table.
    const rows = Array.from({ length: Math.max(1, agentRows.length) },
      (_unused, index) => (index === 0 && current !== '' ? { target_dir: current } : {}))
    setAt(['instances'], rows)
    // Seat identity now comes from the list position, not a top-level field.
    for (const key of ['target_dir', 'seat']) setAt([key], undefined)
  }

  /** Go back to the single-directory shape, keeping the first seat's path. */
  const disableMatch = () => {
    const first = instances?.[0]?.target_dir
    setAt(['instances'], undefined)
    if (typeof first === 'string' && first !== '') setAt(['target_dir'], first)
  }

  /** A new seat takes the first empty row plus a directory; both grow together. */
  const addSeat = () => {
    const free = playerRows.findIndex(slot => slot.type === 'empty')
    if (free < 0) return
    writeSlots(playerRows.map((slot, index) => (
      index === free ? { ...slot, type: 'agent' as const } : slot
    )))
    writeInstance(agentRows.length, {})
  }

  /** Only the last seat is removable, so seat numbers keep matching their rows. */
  const removeLastSeat = () => {
    if (agentRows.length <= 1) return
    let last = -1
    playerRows.forEach((slot, index) => { if (slot.type === 'agent') last = index })
    if (last < 0) return
    // The row becomes idle rather than disappearing: later seats keep their number.
    writeSlots(playerRows.map((slot, index) => (
      index === last ? { ...slot, type: 'empty' as const } : slot
    )))
    const next = (instances ?? []).slice(0, -1)
    setAt(['instances'], next.length === 0 ? [{}] : next)
  }
  const slotsMismatch = mapSlots !== null && !slotsMatchMap(playerRows, mapSlots.waypoints)
  const display = group(content, 'display')
  const backend = typeof display.backend === 'string' ? display.backend : 'source'
  const manifest = status?.manifest ?? null

  /** Text shown for one integer field: the stored value, or empty for default. */
  const intValue = (source: Draft, key: string): string =>
    source[key] === undefined ? '' : String(source[key])

  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 14, fontSize: 13, maxWidth: 900 }}>
      <header style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>RA2YR 配置</h2>
        <span style={{ fontSize: 12, opacity: 0.65 }}>
          {status === null
            ? '读取中…'
            : `${status.ready.startReady ? '已准备' : status.ready.configLoadable ? '已配置，未准备' : '配置不完整'}${
              manifest?.exists === true ? ` · ${manifest.fileCount ?? 0} 个文件` : ''} · 修订 ${shortRevision(status.revision)}`}
        </span>
        <Button variant="ghost" size="sm" onClick={() => { setShowStatus(value => !value) }}>
          {showStatus ? '收起详情' : '详情'}
        </Button>
      </header>

      <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>
        编辑本机配置文件；派生文件（spawn.ini、ddraw.ini、RA2MD.INI 的显示字段）由准备步骤重写，保存不会触发准备。
      </p>

      {error !== null && <p style={{ margin: 0, color: '#e5484d' }}>{error}</p>}
      {notice !== null && <p style={{ margin: 0, color: '#30a46c' }}>{notice}</p>}
      {issues.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, color: '#e5484d' }}>
          {issues.map(issue => (
            <li key={`${issue.path}:${issue.code}:${issue.message}`}>
              {issue.path === '' ? issue.message : `${issue.path}：${issue.message}`}
            </li>
          ))}
        </ul>
      )}

      {job !== null && job.state !== 'idle' && (
        <Panel title="准备任务">
          <PrepareProgressView progress={job.progress} state={job.state} />
          <Row
            label="状态"
            value={`${job.state}${job.exitCode === null ? '' : `（退出码 ${job.exitCode}）`}${
              job.durationMs === null ? '' : `，用时 ${Math.round(job.durationMs / 1000)} 秒`}`}
          />
          {job.message !== null && <Row label="说明" value={job.message} />}
          {job.stdout !== '' && <Row label="输出" value={job.stdout.slice(-600)} />}
          {job.stderr !== '' && <Row label="错误" value={job.stderr.slice(-600)} />}
        </Panel>
      )}

      {status !== null && (
        <>
          {showStatus && (
          <Panel title="当前状态">
            <Row label="配置文件" value={status.path} />
            <Row label="来源" value={status.origin === 'env' ? 'RA2YR_GAME_CONFIG' : '仓库默认路径'} />
            <Row label="修订" value={shortRevision(status.revision)} />
            <Row label="修改时间" value={status.mtimeMs === null ? '—' : new Date(status.mtimeMs).toLocaleString()} />
            <Row label="可读取" value={status.ready.configLoadable ? '是' : '否'} />
            <Row label="可启动" value={status.ready.startReady ? '是' : '否'} />
            {status.parseError !== null && <Row label="解析错误" value={status.parseError} />}
            {status.instances.length > 1 && status.instances.map((instance, index) => (
              <Row
                key={`${instance.targetDir}:${index}`}
                label={`席位 ${index + 1}`}
                value={`${instance.targetDir}（${instance.manifest === null
                  ? '未准备'
                  : instance.manifest.valid ? '已准备' : '记录无效'}）`}
              />
            ))}
            {manifest !== null && (
              <Row
                label="准备记录"
                value={manifest.exists
                  ? `${manifest.valid ? '有效' : '无效'}（${manifest.fileCount ?? 0} 个文件，启动器${manifest.launcherExists ? '存在' : '缺失'}）`
                  : '不存在'}
              />
            )}
          </Panel>
          )}

          {showJson
            ? (
                <textarea
                  spellCheck={false}
                  value={draft}
                  onChange={event => { setDraft(event.target.value) }}
                  style={{
                    width: '100%', minHeight: 340, fontFamily: 'ui-monospace, monospace', fontSize: 12,
                    lineHeight: 1.5, padding: 10, boxSizing: 'border-box', borderRadius: 8,
                  }}
                />
              )
            : (
                <>
                  <div role="tablist" aria-label="设置分区" style={{
                    display: 'flex', gap: 4, borderBottom: '1px solid rgba(128,128,128,0.2)',
                  }}>
                    {FORM_TABS.map(([id, label]) => (
                      <button
                        key={id}
                        type="button"
                        role="tab"
                        id={`ra2yr-tab-${id}`}
                        aria-selected={tab === id}
                        aria-controls="ra2yr-form-panel"
                        onClick={() => { setTab(id) }}
                        style={{
                          appearance: 'none', background: 'none', cursor: 'pointer', fontSize: 13,
                          border: 'none', marginBottom: -1, padding: '6px 10px',
                          borderBottom: tab === id ? '2px solid #3b82f6' : '2px solid transparent',
                          color: 'inherit', opacity: tab === id ? 1 : 0.65,
                          fontWeight: tab === id ? 600 : 400,
                        }}
                      >
                        {label}
                      </button>
                    ))}
                  </div>

                  <div
                    role="tabpanel"
                    id="ra2yr-form-panel"
                    aria-labelledby={`ra2yr-tab-${tab}`}
                    style={{ display: 'flex', flexDirection: 'column', gap: 14 }}
                  >
                    {tab === 'match' && (
                      <>
                        <Panel
                          title="席位目录"
                          hint={instances === null
                            ? '当前是单实例配置：本文件只描述一个游戏目录。'
                            : '每个 agent 槽位对应一个目录，列表顺序就是席位顺序；端口缺省从基端口递增。'}
                        >
                          {poolRoot !== null
                            ? (
                                <>
                                  <Field
                                    label="目录池根路径"
                                    value={poolRoot}
                                    placeholder="/mnt/d/Games/ra2yr-instances"
                                    onChange={value => { setAt(['instances_root'], value) }}
                                  />
                                  <p style={{ margin: 0, fontSize: 12, opacity: 0.7 }}>
                                    {agentRows.length === 0
                                      ? '先在上方把至少一个槽位设为 Agent。'
                                      : `席位依次使用${Array.from({ length: agentRows.length },
                                        (_unused, index) => ` inst-${index + 1}`).join('、')}；只准备并启动本局涉及的目录，其余不动。`}
                                  </p>
                                  <div style={{ display: 'flex', gap: 8 }}>
                                    <Button variant="ghost" size="sm" onClick={disablePool}>改回单实例</Button>
                                  </div>
                                </>
                              )
                            : instances === null
                            ? (
                                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                                  <span style={{ fontSize: 12, opacity: 0.7 }}>
                                    目录在「高级配置 → 路径」里填写；多个目录打同一局时改在这里。
                                  </span>
                                  <Button variant="outline" size="sm" onClick={enableMatch}>
                                    改为多席位对局
                                  </Button>
                                  <Button variant="outline" size="sm" onClick={enablePool}>
                                    改为目录池
                                  </Button>
                                </div>
                              )
                            : (
                                <>
                                  <MatchInstancesEditor
                                    instances={instances}
                                    prepared={status?.instances ?? []}
                                    onEdit={writeInstance}
                                  />
                                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                                    <Button variant="outline" size="sm" onClick={addSeat}>添加席位</Button>
                                    <Button variant="ghost" size="sm" disabled={instances.length <= 1}
                                      onClick={removeLastSeat}>删除末位</Button>
                                    <Button variant="ghost" size="sm" onClick={disableMatch}>改回单实例</Button>
                                  </div>
                                  <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>
                                    席位 {Math.min(instances.length, agentRows.length)} 个目录对应 {agentRows.length} 个 agent；
                                    两者必须一致。保存后点「准备游戏」会依次准备所有目录。
                                  </p>
                                </>
                              )}
                        </Panel>

                        <Panel
                          title="玩家槽位"
                          hint={mapSlots === null || mapSlots.startingPoints === 0
                            ? '还没读到地图的出生点数量，先按 8 个槽位显示。'
                            : `这张地图能放 ${mapSlots.startingPoints} 名玩家；超出的行置灰。`}
                        >
                          {slotsMismatch && (
                            <div role="alert" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                              <span style={{ color: '#e5484d' }}>已有玩家超出地图容量或出生点无效，准备前请调整。</span>
                              <Button variant="outline" size="sm" onClick={() => {
                                writeSlots(fitSlotsToMap(playerRows, mapSlots!.waypoints))
                              }}>清空超额槽位并重排出生点</Button>
                            </div>
                          )}
                          <PlayerSlotsEditor
                            slots={playerRows}
                            mapSlots={mapSlots}
                            onChange={writeSlots}
                          />
                        </Panel>

                        <Panel title="对局" hint="未填写的字段使用准备脚本的默认值。">
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                            <Field
                              label="玩家名"
                              value={typeof spawn.name === 'string' ? spawn.name : ''}
                              placeholder={String(SPAWN_DEFAULTS.name)}
                              onChange={value => { setAt(['spawn', 'name'], value) }}
                            />
                          </div>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                            {SPAWN_SLIDERS.map(([key, label, fallback, low, high, step]) => (
                              <SliderField
                                key={key}
                                label={`${label}（${low}–${high}）`}
                                value={intValue(spawn, key)}
                                fallback={fallback}
                                min={low}
                                max={high}
                                {...step === undefined ? {} : { step }}
                                onChange={value => { numberAt(['spawn', key], value) }}
                              />
                            ))}
                          </div>
                          <div style={{
                            display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(180px, 1fr))',
                            gap: '8px 16px',
                          }}>
                            {SPAWN_BOOLS.map(([key, label, fallback]) => (
                              <Checkbox
                                key={key}
                                label={label}
                                checked={spawn[key] === undefined ? fallback : spawn[key] === true}
                                onChange={next => { setAt(['spawn', key], next) }}
                              />
                            ))}
                          </div>
                          {advanced && (
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                              {SPAWN_ADVANCED_INTS.map(([key, label, low, high]) => (
                                <Field
                                  key={key}
                                  numeric
                                  label={`${label}（${low}–${high}）`}
                                  value={intValue(spawn, key)}
                                  placeholder={String(SPAWN_DEFAULTS[key])}
                                  onChange={value => { numberAt(['spawn', key], value) }}
                                />
                              ))}
                            </div>
                          )}
                        </Panel>
                      </>
                    )}

                    {tab === 'map' && (
                      <Panel title="地图" hint="选择只修改草稿；请先保存，再准备游戏。">
                        <MapSelector
                          rpc={rpc}
                          directory={typeof content.maps_dir === 'string' ? content.maps_dir : ''}
                          mapPath={mapPath}
                          onDirectoryChange={value => { setAt(['maps_dir'], value === '' ? undefined : value) }}
                          onSelect={value => { setAt(['map_file'], value) }}
                        />
                      </Panel>
                    )}

                    {tab === 'display' && (
                      <>
                        <Panel title="显示">
                          {backend === 'cnc-ddraw'
                            ? (
                                <>
                                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                                    {DISPLAY_INTS.map(([key, label, fallback, low, high]) => (
                                      <Field
                                        key={key}
                                        numeric
                                        label={`${label}（${low}–${high}）`}
                                        value={intValue(display, key)}
                                        placeholder={String(displayDefault(key, display, fallback))}
                                        onChange={value => { numberAt(['display', key], value) }}
                                      />
                                    ))}
                                  </div>
                                  <div style={{
                                    display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))',
                                    gap: '8px 16px',
                                  }}>
                                    {DISPLAY_BOOLS.map(([key, label]) => (
                                      <Checkbox
                                        key={key}
                                        label={label}
                                        checked={display[key] !== false}
                                        onChange={next => { setAt(['display', key], next) }}
                                      />
                                    ))}
                                  </div>
                                </>
                              )
                            : (
                                <p style={{ margin: 0, opacity: 0.7 }}>
                                  当前沿用安装目录的显示设置。窗口化与分辨率需要切换到 cnc-ddraw 后端，展开高级配置后修改后端。
                                </p>
                              )}
                        </Panel>

                        {advanced && (
                          <>
                            <Panel title="显示（高级）">
                              <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                                <span style={{ fontSize: 12, opacity: 0.65 }}>后端</span>
                                <select value={backend} onChange={event => { switchBackend(event.target.value) }}>
                                  <option value="source">source（沿用安装目录）</option>
                                  <option value="cnc-ddraw">cnc-ddraw（窗口化）</option>
                                </select>
                              </label>
                              {backend === 'cnc-ddraw' && (
                                <Field
                                  label="cnc-ddraw 归档路径"
                                  value={typeof display.archive === 'string' ? display.archive : ''}
                                  onChange={value => { setAt(['display', 'archive'], value) }}
                                />
                              )}
                            </Panel>

                            <Panel title="路径">
                              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12 }}>
                                {PATH_FIELDS.filter(([key]) => !((instances !== null || poolRoot !== null) && key === 'target_dir'))
                                  .map(([key, label]) => (
                                  <Field
                                    key={key}
                                    label={label}
                                    value={typeof content[key] === 'string' ? content[key] as string : ''}
                                    onChange={value => { setAt([key], value) }}
                                  />
                                  ))}
                              </div>
                              <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>
                                改路径不会迁移已准备的目录；windows_python 会被准备脚本拼进命令执行，改前确认来源可信。
                              </p>
                            </Panel>
                          </>
                        )}
                      </>
                    )}
                  </div>
                </>
              )}

        </>
      )}

      <footer style={{
        display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap',
        borderTop: '1px solid rgba(128,128,128,0.2)', paddingTop: 12,
      }}>
        <Button variant="ghost" size="sm" onClick={() => { setAdvanced(value => !value) }}>
          {advanced ? '收起高级配置' : '展开高级配置'}
        </Button>
        <Button variant="ghost" size="sm" onClick={toggleJsonView}>
          {showJson ? '表单视图' : 'JSON 视图'}
        </Button>
        <div style={{ display: 'flex', gap: 8, marginLeft: 'auto' }}>
          <Button variant="outline" size="sm" disabled={busy} onClick={() => { void load() }}>
            {busy ? '处理中…' : '重新读取'}
          </Button>
          <Button variant="outline" size="sm" disabled={busy || status === null || job?.state === 'running' || slotsMismatch}
            onClick={() => { void prepare() }}>
            {job?.state === 'running' ? '准备中…' : '准备游戏'}
          </Button>
          <Button variant="primary" size="sm" disabled={busy || status === null} onClick={() => { void save() }}>
            保存
          </Button>
        </div>
      </footer>
    </section>
  )
}

/**
 * Mode toggle for one battle session, rendered beside the permission control.
 * @param props - the session it belongs to and the RPC face.
 * @returns the button, or nothing outside a battle session.
 */
function ReviewToggle({ sessionId, rpc, presetOf, subscribe }: {
  sessionId: string
  rpc: ClientRpc
  presetOf: () => string | undefined
  subscribe: (listener: () => void) => () => void
}) {
  const [state, setState] = useState<ModeState | null>(null)
  const [preset, setPreset] = useState<string | undefined>(() => presetOf())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // The session header records the preset it was created with; the projection
  // is what follows a later switch, so the button reads that instead.
  useEffect(() => {
    setPreset(presetOf())
    return subscribe(() => { setPreset(presetOf()) })
  }, [presetOf, subscribe])

  const refresh = useCallback(async () => {
    const result = await rpc.call('/api', STATE_METHOD, { sessionId })
    if (result?.ok) setState(result.value as ModeState)
  }, [rpc, sessionId])

  useEffect(() => { void refresh() }, [refresh])

  const toggle = useCallback(async () => {
    if (state === null) return
    setBusy(true)
    try {
      const result = await rpc.call('/api', GRANT_METHOD, { sessionId, review: !state.review })
      setError(result?.ok ? null : `${result?.error?.code ?? 'error'}`)
      await refresh()
    } finally {
      setBusy(false)
    }
  }, [refresh, rpc, sessionId, state])

  if (state === null || preset !== 'ra2yr') return null
  if (error !== null) {
    return <Button variant="ghost" size="sm" disabled>{`失败:${error}`}</Button>
  }
  return (
    <Button variant="ghost" size="sm" disabled={busy} onClick={() => { void toggle() }}
      title={state.live
        ? (state.review ? '当前为复盘模式，点击恢复对战' : '当前为对战模式，点击放开编辑工具')
        : '会话空闲：选择会记账，下一轮生效'}>
      {state.review ? '复盘' : '对战'}
    </Button>
  )
}

/**
 * Register the settings card.
 * @param ctx - browser plugin context carrying slots and the RPC connection.
 */
export function apply(ctx: {
  slots: {
    inject(name: string, register: () => () => void): void
    register<P>(options: Record<string, unknown>, component: (props: P) => ReactNode): () => void
  }
  get(name: string): unknown
}): void {
  const connection = ctx.get('connection') as { rpc: ClientRpc } | undefined
  if (connection === undefined) return
  // The permission control owns its own single slot; this list sits right after
  // it in the composer tool row, so the toggle lands beside it.
  const sessions = ctx.get('sessions') as SessionsFace | undefined
  const presetOf = (sessionId: string): string | undefined => {
    const summary = sessions?.list.getSnapshot().byId[sessionId]
    const value = summary?.projectionValues?.agentPreset
    return typeof value === 'string' ? value : undefined
  }

  ctx.slots.inject('conversation.input.left', () => ctx.slots.register({
    name: 'conversation.input.left',
    id: 'ra2yr-review',
    order: 10,
    inject: (sessionId: string) => ({
      sessionId,
      rpc: connection.rpc,
      presetOf: () => presetOf(sessionId),
      subscribe: (listener: () => void) => sessions?.list.subscribe(listener) ?? (() => {}),
    }),
  }, ReviewToggle))

  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section',
    id: SECTION_ID,
    order: 40,
    label: () => 'RA2YR 配置',
    inject: () => ({ rpc: connection.rpc }),
  }, ConfigSection))
}
