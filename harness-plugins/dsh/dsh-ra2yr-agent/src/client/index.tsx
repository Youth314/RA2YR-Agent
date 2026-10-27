/**
 * Settings page for the game runtime configuration.
 *
 * The page reads a snapshot through DSH's authenticated `/api` bridge and edits
 * the raw JSON in place. Saving is explicit: the draft is posted with the
 * revision it was based on, so a file changed by someone else is refused
 * instead of overwritten. Preparation itself stays a separate step — saving a
 * file must not start a multi-gigabyte directory rewrite.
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

/** Section identity shown in the settings navigation. */
const SECTION_ID = 'ra2yr-config'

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

/** Cut a revision hash down to something a person can compare by eye. */
function shortRevision(revision: string | null): string {
  if (revision === null) return '—'
  return revision.length > 19 ? `${revision.slice(0, 19)}…` : revision
}

/** One "label: value" row. */
function Row({ label, value }: { label: string, value: string }) {
  return (
    <div style={{ display: 'flex', gap: 12, padding: '2px 0' }}>
      <span style={{ minWidth: 96, opacity: 0.65 }}>{label}</span>
      <span style={{ wordBreak: 'break-all' }}>{value}</span>
    </div>
  )
}

/**
 * The configuration card.
 * @param props - injected RPC face.
 * @returns the card, or a status line while loading or after a failure.
 */
function ConfigSection({ rpc }: ConfigSectionProps) {
  const [status, setStatus] = useState<ConfigStatus | null>(null)
  const [draft, setDraft] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [issues, setIssues] = useState<ConfigIssue[]>([])
  const [busy, setBusy] = useState(false)

  const adopt = useCallback((next: ConfigStatus) => {
    setStatus(next)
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

  const save = useCallback(async () => {
    if (status === null) return
    setBusy(true)
    setNotice(null)
    setIssues([])
    try {
      let content: unknown
      try {
        content = JSON.parse(draft)
      } catch (cause: unknown) {
        setError(`草稿不是合法 JSON：${cause instanceof Error ? cause.message : String(cause)}`)
        return
      }
      const result = await rpc.call('/api', SAVE_METHOD, { content, baseRevision: status.revision })
      if (!result?.ok) {
        setError(result?.error?.message ?? '保存失败')
        setIssues(result?.error?.details?.issues ?? [])
        return
      }
      const value = result.value as SaveValue
      setError(null)
      setNotice(`已保存，修订 ${shortRevision(value.revision)}`)
      // Re-read instead of trusting the draft: serialization changes the bytes.
      await load()
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [draft, load, rpc, status])

  const manifest = status?.manifest ?? null
  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 15 }}>RA2YR 配置</h2>
        <button type="button" disabled={busy} onClick={() => { void load() }}>
          {busy ? '处理中…' : '重新读取'}
        </button>
        <button type="button" disabled={busy || status === null} onClick={() => { void save() }}>
          保存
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
          <textarea
            spellCheck={false}
            value={draft}
            onChange={event => { setDraft(event.target.value) }}
            style={{
              width: '100%', minHeight: 220, fontFamily: 'monospace', fontSize: 12,
              lineHeight: 1.5, padding: 8, boxSizing: 'border-box',
            }}
          />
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
