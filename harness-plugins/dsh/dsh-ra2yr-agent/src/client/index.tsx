/**
 * Settings page for the game runtime configuration.
 *
 * The page reads a snapshot through DSH's authenticated `/api` bridge, edits a
 * local copy of the document, and posts it back with the revision it started
 * from, so a file changed by someone else is refused instead of overwritten.
 * Preparation is a separate step: saving a file must not start a multi-gigabyte
 * directory rewrite.
 *
 * Field rules mirror `prepare_game.py` and `game_display.py`, but only for the
 * shape the page renders; anything about paths existing or digests matching
 * stays with the preparation step.
 *
 * The types here are a deliberate local mirror: importing the host module would
 * pull `node:fs` into the browser bundle.
 *
 * @module dsh-ra2yr-agent/client
 */

import { useCallback, useEffect, useState } from 'react'

/** Endpoints the host registers. */
const STATUS_METHOD = 'ra2yr-config/status'
const SAVE_METHOD = 'ra2yr-config/save'
const PREPARE_METHOD = 'ra2yr-config/prepare'
const PREPARE_STATUS_METHOD = 'ra2yr-config/prepare-status'

/** Section identity shown in the settings navigation. */
const SECTION_ID = 'ra2yr-config'

/** Path fields; editable, but only a re-prepared directory picks them up. */
const PATH_FIELDS: Array<[string, string]> = [
  ['source_dir', '游戏源目录'],
  ['target_dir', '准备目标目录'],
  ['spawner_archive', '出生程序归档'],
  ['map_file', '地图文件'],
  ['artifacts_dir', '引擎产物目录'],
  ['windows_python', 'Windows Python'],
]

/** `prepare_game.SPAWN_SETTINGS` integer fields. */
const SPAWN_INTS: Array<[string, string, number, number]> = [
  ['color', '颜色', 0, 8],
  ['ai_players', 'AI 玩家数', 0, 7],
  ['ai_difficulty', 'AI 难度', 0, 2],
  ['credits', '初始资金', 0, 100000],
  ['game_speed', '游戏速度（越大越慢）', 0, 6],
  ['unit_count', '初始单位数', 0, 100],
  ['tech_level', '科技等级', 0, 10],
  ['seed', '随机种子', 0, 2147483647],
]

/** `prepare_game.SPAWN_SETTINGS` boolean fields. */
const SPAWN_BOOLS: Array<[string, string]> = [
  ['short_game', '短局'],
  ['crates', '箱子'],
  ['mcv_redeploy', '基地车可回收'],
  ['multi_engineer', '多工程师'],
  ['build_off_ally', '盟友基地建造'],
  ['bases', '初始基地'],
  ['superweapons', '超级武器'],
  ['harvester_truce', '矿车停战'],
  ['bridge_destroy', '桥可摧毁'],
  ['allies_allowed', '允许结盟'],
]

/** cnc-ddraw integer fields, with their defaults. */
const DISPLAY_INTS: Array<[string, string, number, number, number]> = [
  ['width', '渲染宽度', 1280, 640, 8192],
  ['height', '渲染高度', 720, 480, 8192],
  ['window_width', '窗口宽度', 1280, 320, 8192],
  ['window_height', '窗口高度', 720, 320, 8192],
]

/** cnc-ddraw boolean fields. */
const DISPLAY_BOOLS: Array<[string, string]> = [
  ['windowed', '窗口化'],
  ['border', '窗口边框'],
  ['resizable', '可缩放'],
]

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
  manifest: {
    path: string
    exists: boolean
    valid: boolean
    targetDir: string | null
    launcherExists: boolean
    fileCount: number | null
    error: string | null
  } | null
  ready: { configLoadable: boolean, startReady: boolean }
}

/** One refused field from the host validator. */
interface ConfigIssue {
  path: string
  code: string
  severity: 'error' | 'warning'
  message: string
}

/** Saved revision plus what the preparation step would do next. */
interface SaveValue {
  revision: string
  previousRevision: string | null
  prepare: { mode: 'create' | 'update' | 'blocked', reason: string | null }
  issues: ConfigIssue[]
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
}

/** Result envelope carried inside every reply. */
type Reply<T> =
  | { ok: true, value: T }
  | { ok: false, error: { code: string, message: string, details?: { issues?: ConfigIssue[] } } }

/** Client-side Connection RPC face; transport and auth belong to DSH. */
interface ClientRpc {
  call(channel: string, endpoint: string, payload: unknown, signal?: AbortSignal): Promise<Reply<unknown>>
}

/** Cordis services this browser half needs. */
export const inject = ['slots', 'connection']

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

/** Cut a revision hash down to something a person can compare by eye. */
function shortRevision(revision: string | null): string {
  if (revision === null) return '—'
  return revision.length > 19 ? `${revision.slice(0, 19)}…` : revision
}

/** One "label: value" row. */
function Row({ label, value }: { label: string, value: string }) {
  return (
    <div style={{ display: 'flex', gap: 12, padding: '2px 0' }}>
      <span style={{ minWidth: 116, opacity: 0.65 }}>{label}</span>
      <span style={{ wordBreak: 'break-all' }}>{value}</span>
    </div>
  )
}

/** One labelled text input. */
function Field({ label, value, onChange }: {
  label: string
  value: string
  onChange: (raw: string) => void
}) {
  return (
    <label style={{ display: 'flex', flexDirection: 'column', gap: 2, minWidth: 200, flex: '1 1 200px' }}>
      <span style={{ fontSize: 12, opacity: 0.7 }}>{label}</span>
      <input
        type="text"
        value={value}
        onChange={event => { onChange(event.target.value) }}
        style={{ fontFamily: 'monospace', fontSize: 12, padding: 4 }}
      />
    </label>
  )
}

/** One labelled checkbox. */
function Toggle({ label, checked, onChange }: {
  label: string
  checked: boolean
  onChange: (next: boolean) => void
}) {
  return (
    <label style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 150 }}>
      <input type="checkbox" checked={checked} onChange={event => { onChange(event.target.checked) }} />
      <span style={{ fontSize: 12 }}>{label}</span>
    </label>
  )
}

/**
 * The configuration card.
 * @param props - injected RPC face.
 * @returns the card, or a status line while loading or after a failure.
 */
function ConfigSection({ rpc }: ConfigSectionProps) {
  const [status, setStatus] = useState<ConfigStatus | null>(null)
  const [content, setContent] = useState<Draft>({})
  const [draft, setDraft] = useState('')
  const [showJson, setShowJson] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [issues, setIssues] = useState<ConfigIssue[]>([])
  const [busy, setBusy] = useState(false)
  const [job, setJob] = useState<PrepareSnapshot | null>(null)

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

  // Preparation is a background job: poll while it runs and refresh the status
  // once it settles, since the prepared directory is what the status describes.
  useEffect(() => {
    if (job?.state !== 'running') return undefined
    const timer = setInterval(() => {
      void rpc.call('/api', PREPARE_STATUS_METHOD, {}).then((result) => {
        if (!result?.ok) return
        const next = result.value as PrepareSnapshot
        setJob(next)
        if (next.state !== 'running') void load()
      })
    }, 1500)
    return () => { clearInterval(timer) }
  }, [job?.state, load, rpc])

  // Keep the JSON view in step with the form; typing in the JSON view does not
  // touch `content` until it is parsed again on save.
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
        if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
          setContent(parsed as Draft)
        }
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
    if (!window.confirm('准备会按配置重写目标目录，并要求游戏已关闭。继续？')) return
    setBusy(true)
    setNotice(null)
    try {
      const result = await rpc.call('/api', PREPARE_METHOD, {})
      if (!result?.ok) {
        setError(result?.error?.message ?? '无法开始准备')
        return
      }
      const value = result.value as { accepted: boolean, mode: string, job: PrepareSnapshot }
      setJob(value.job)
      setError(null)
      setNotice(value.accepted ? `已开始准备（${value.mode}）` : '已有准备任务在运行')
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
      await load()
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [content, draft, load, rpc, showJson, status])

  const spawn = group(content, 'spawn')
  const display = group(content, 'display')
  const backend = typeof display.backend === 'string' ? display.backend : 'source'
  const manifest = status?.manifest ?? null

  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: 13 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 15 }}>RA2YR 配置</h2>
        <button type="button" disabled={busy} onClick={() => { void load() }}>
          {busy ? '处理中…' : '重新读取'}
        </button>
        <button type="button" disabled={busy || status === null} onClick={() => { void save() }}>
          保存
        </button>
        <button type="button" disabled={busy || status === null || job?.state === 'running'} onClick={() => { void prepare() }}>
          {job?.state === 'running' ? '准备中…' : '准备游戏'}
        </button>
        <button type="button" onClick={toggleJsonView}>
          {showJson ? '表单视图' : 'JSON 视图'}
        </button>
      </div>
      <p style={{ margin: 0, opacity: 0.7 }}>
        编辑本机配置文件；派生文件（spawn.ini、ddraw.ini、RA2MD.INI 的显示字段）由准备步骤重写，保存不会触发准备。
      </p>
      {error !== null && <p style={{ margin: 0, color: '#c0392b' }}>{error}</p>}
      {notice !== null && <p style={{ margin: 0, color: '#1e8449' }}>{notice}</p>}
      {issues.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18, color: '#c0392b' }}>
          {issues.map(issue => (
            <li key={`${issue.path}:${issue.code}:${issue.message}`}>
              {issue.path === '' ? issue.message : `${issue.path}：${issue.message}`}
            </li>
          ))}
        </ul>
      )}
      {job !== null && job.state !== 'idle' && (
        <div style={{ backgroundColor: '#8881', padding: 8, borderRadius: 6, fontSize: 12 }}>
          <Row
            label="准备任务"
            value={`${job.state}${job.exitCode === null ? '' : `（退出码 ${job.exitCode}）`}${
              job.durationMs === null ? '' : `，用时 ${Math.round(job.durationMs / 1000)} 秒`}`}
          />
          {job.message !== null && <Row label="说明" value={job.message} />}
          {job.stdout !== '' && <Row label="输出" value={job.stdout.slice(-600)} />}
          {job.stderr !== '' && <Row label="错误" value={job.stderr.slice(-600)} />}
        </div>
      )}
      {status !== null && (
        <>
          <Row label="配置文件" value={status.path} />
          <Row label="来源" value={status.origin === 'env' ? 'RA2YR_GAME_CONFIG' : '仓库默认路径'} />
          <Row label="修订" value={shortRevision(status.revision)} />
          <Row label="修改时间" value={status.mtimeMs === null ? '—' : new Date(status.mtimeMs).toLocaleString()} />
          <Row label="可读取" value={status.ready.configLoadable ? '是' : '否'} />
          <Row label="可启动" value={status.ready.startReady ? '是' : '否'} />
          {status.parseError !== null && <Row label="解析错误" value={status.parseError} />}
          {manifest !== null && (
            <Row
              label="准备记录"
              value={manifest.exists
                ? `${manifest.valid ? '有效' : '无效'}（${manifest.fileCount ?? 0} 个文件，启动器${manifest.launcherExists ? '存在' : '缺失'}）`
                : '不存在'}
            />
          )}

          {showJson
            ? (
                <textarea
                  spellCheck={false}
                  value={draft}
                  onChange={event => { setDraft(event.target.value) }}
                  style={{
                    width: '100%', minHeight: 320, fontFamily: 'monospace', fontSize: 12,
                    lineHeight: 1.5, padding: 8, boxSizing: 'border-box',
                  }}
                />
              )
            : (
                <>
                  <fieldset style={{ border: '1px solid #8884', padding: 10, borderRadius: 6 }}>
                    <legend style={{ fontSize: 12, opacity: 0.8 }}>路径</legend>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                      {PATH_FIELDS.map(([key, label]) => (
                        <Field
                          key={key}
                          label={label}
                          value={typeof content[key] === 'string' ? content[key] as string : ''}
                          onChange={value => { setAt([key], value) }}
                        />
                      ))}
                    </div>
                    <p style={{ margin: '8px 0 0', fontSize: 12, opacity: 0.7 }}>
                      改路径不会迁移已准备的目录；windows_python 会被准备脚本拼进命令执行，改前确认来源可信。
                    </p>
                  </fieldset>

                  <fieldset style={{ border: '1px solid #8884', padding: 10, borderRadius: 6 }}>
                    <legend style={{ fontSize: 12, opacity: 0.8 }}>对局（spawn.ini）</legend>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
                      <Field
                        label="玩家名"
                        value={typeof spawn.name === 'string' ? spawn.name : ''}
                        onChange={value => { setAt(['spawn', 'name'], value) }}
                      />
                      {SPAWN_INTS.map(([key, label, low, high]) => (
                        <Field
                          key={key}
                          label={`${label}（${low}–${high}）`}
                          value={spawn[key] === undefined ? '' : String(spawn[key])}
                          onChange={value => { numberAt(['spawn', key], value) }}
                        />
                      ))}
                    </div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 }}>
                      {SPAWN_BOOLS.map(([key, label]) => (
                        <Toggle
                          key={key}
                          label={label}
                          checked={spawn[key] === true}
                          onChange={next => { setAt(['spawn', key], next) }}
                        />
                      ))}
                    </div>
                    <p style={{ margin: '8px 0 0', fontSize: 12, opacity: 0.7 }}>
                      未填写的字段由准备脚本使用默认值；布尔值必须是真正的开关，写成 1 或 “On” 会被拒绝。
                    </p>
                  </fieldset>

                  <fieldset style={{ border: '1px solid #8884', padding: 10, borderRadius: 6 }}>
                    <legend style={{ fontSize: 12, opacity: 0.8 }}>显示（RA2MD.INI 与 ddraw）</legend>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <span style={{ fontSize: 12, opacity: 0.7 }}>后端</span>
                      <select value={backend} onChange={event => { switchBackend(event.target.value) }}>
                        <option value="source">source（沿用安装目录）</option>
                        <option value="cnc-ddraw">cnc-ddraw（窗口化）</option>
                      </select>
                    </label>
                    {backend === 'cnc-ddraw' && (
                      <>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 8 }}>
                          <Field
                            label="后归档路径"
                            value={typeof display.archive === 'string' ? display.archive : ''}
                            onChange={value => { setAt(['display', 'archive'], value) }}
                          />
                          {DISPLAY_INTS.map(([key, label, fallback, low, high]) => (
                            <Field
                              key={key}
                              label={`${label}（${low}–${high}）`}
                              value={display[key] === undefined ? String(fallback) : String(display[key])}
                              onChange={value => { numberAt(['display', key], value) }}
                            />
                          ))}
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 8 }}>
                          {DISPLAY_BOOLS.map(([key, label]) => (
                            <Toggle
                              key={key}
                              label={label}
                              checked={display[key] !== false}
                              onChange={next => { setAt(['display', key], next) }}
                            />
                          ))}
                        </div>
                      </>
                    )}
                  </fieldset>
                </>
              )}
        </>
      )}
    </section>
  )
}

/**
 * Register the settings card.
 * @param ctx - browser plugin context carrying slots and the RPC connection.
 */
export function apply(ctx: {
  slots: {
    inject(name: string, register: () => () => void): void
    register(options: Record<string, unknown>, component: typeof ConfigSection): () => void
  }
  get(name: string): unknown
}): void {
  const connection = ctx.get('connection') as { rpc: ClientRpc } | undefined
  if (connection === undefined) return
  ctx.slots.inject('settings.section', () => ctx.slots.register({
    name: 'settings.section',
    id: SECTION_ID,
    order: 40,
    label: () => 'RA2YR 配置',
    inject: () => ({ rpc: connection.rpc }),
  }, ConfigSection))
}
