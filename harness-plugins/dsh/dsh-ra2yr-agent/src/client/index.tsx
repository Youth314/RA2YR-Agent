/**
 * Settings page for the game runtime configuration.
 *
 * Read-only for now: the page shows which file the checkout uses, its revision
 * and whether the prepared instance is usable. Data comes through DSH's own
 * authenticated `/api` bridge, so the page carries no credential of its own.
 *
 * The types here are a deliberate local mirror: importing the host module would
 * pull `node:fs` into the browser bundle.
 *
 * @module dsh-ra2yr-agent/client
 */

import { useCallback, useEffect, useState } from 'react'

/** Endpoint the host registers for one read-only snapshot. */
const STATUS_METHOD = 'ra2yr-config/status'

/** Page label and section identity. */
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
  ready: { configLoadable: boolean; startReady: boolean }
}

/** Result envelope the host returns inside the RPC reply. */
type StatusResult =
  | { ok: true; value: ConfigStatus }
  | { ok: false; error: { code: string; message: string } }

/** Client-side Connection RPC face; the transport and auth belong to DSH. */
interface ClientRpc {
  call(channel: string, endpoint: string, payload: unknown, signal?: AbortSignal): Promise<StatusResult>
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
function Row({ label, value }: { label: string; value: string }) {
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
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setBusy(true)
    try {
      const result = await rpc.call('/api', STATUS_METHOD, {})
      if (!result?.ok) throw new Error(result?.error?.message ?? '配置读取失败')
      setStatus(result.value)
      setError(null)
    } catch (cause: unknown) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }, [rpc])

  useEffect(() => { void load() }, [load])

  const manifest = status?.manifest ?? null
  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 15 }}>游戏配置</h2>
        <button type="button" disabled={busy} onClick={() => { void load() }}>
          {busy ? '读取中…' : '刷新'}
        </button>
      </div>
      <p style={{ margin: 0, opacity: 0.7 }}>
        只读取本机配置；本页暂不支持修改，改动仍需编辑文件后重新准备。
      </p>
      {error !== null && <p style={{ margin: 0, color: '#c0392b' }}>{error}</p>}
      {status !== null && (
        <>
          <Row label="配置文件" value={status.path} />
          <Row label="来源" value={status.origin === 'env' ? 'RA2YR_GAME_CONFIG' : '仓库默认路径'} />
          <Row label="存在" value={status.exists ? '是' : '否'} />
          <Row label="修订" value={shortRevision(status.revision)} />
          <Row label="大小" value={status.size === null ? '—' : `${status.size} 字节`} />
          <Row
            label="修改时间"
            value={status.mtimeMs === null ? '—' : new Date(status.mtimeMs).toLocaleString()}
          />
          <Row label="可读取" value={status.ready.configLoadable ? '是' : '否'} />
          <Row label="可启动" value={status.ready.startReady ? '是' : '否'} />
          {status.parseError !== null && <Row label="解析错误" value={status.parseError} />}
          {manifest !== null && (
            <>
              <Row label="准备记录" value={manifest.path} />
              <Row
                label="记录状态"
                value={manifest.exists
                  ? `${manifest.valid ? '有效' : '无效'}（${manifest.fileCount ?? 0} 个文件）`
                  : '不存在'}
              />
              <Row label="启动器" value={manifest.launcherExists ? '存在' : '缺失'} />
              {manifest.error !== null && <Row label="记录问题" value={manifest.error} />}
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
    label: () => '红警配置',
    inject: () => ({ rpc: connection.rpc }),
  }, ConfigSection))
}
