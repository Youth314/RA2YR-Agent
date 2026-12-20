/**
 * The 对局 settings section: register a match, start and stop it, and show the
 * per-seat keys an agent presents to `connect_seat`.
 *
 * Every fact this panel shows comes from `ra2yr-match/status`. The actions
 * answer with a job instead of a result, so the panel re-reads the status after
 * each one and keeps polling while a job runs or a match is running; an action
 * never waits for the process work to finish.
 *
 * The seat keys are shown plainly as soon as the section opens, because the
 * person standing at the machine is the one who hands them to the agents. They
 * are re-read when the match changes, after an action that may have rotated
 * them, and on demand; the panel never derives a key of its own.
 *
 * Copy is Chinese and inline, matching the configuration section beside it: the
 * section shares that surface's primitives and has no i18n namespace of its own.
 *
 * @module dsh-ra2yr-agent/client/match-panel
 */

import { Button, StateDot, Tag, writeClipboard, type TagTone } from '@deepseek-ai/dsh-client-ui-primitives/client'
import { type CSSProperties, type ReactNode, useCallback, useEffect, useRef, useState } from 'react'
import type { ClientRpc } from './index'
import type {
  MatchJobView, MatchKeysView, MatchPanelStatus, MatchProcessState,
  MatchSeatKeyView, MatchSeatView, MatchView,
} from '../match-view'

/** Endpoints the host registers. */
const STATUS_METHOD = 'ra2yr-match/status'
const REGISTER_METHOD = 'ra2yr-match/register'
const START_METHOD = 'ra2yr-match/start'
const STOP_METHOD = 'ra2yr-match/stop'
const RESET_METHOD = 'ra2yr-match/reset'
const KEYS_METHOD = 'ra2yr-match/keys'

/** How often a running job is re-read; `list_matches` probes every seat. */
const POLL_MS = 2000

/** Idle polling while a match is live but no job runs. */
const POLL_IDLE_MS = 15000

/** A wedged host or child must show as an error, not an endless 处理中. */
const REQUEST_TIMEOUT_MS = 20000

/** Process state as a person reads it. */
const SEAT_STATE_LABEL: Readonly<Record<MatchProcessState, string>> = {
  starting: '启动中',
  running: '运行中',
  stopped: '已停止',
  error: '异常',
  unknown: '未知',
}

/** Match state, which adds the two aggregate forms the seats do not have. */
const MATCH_STATE_LABEL: Readonly<Record<MatchView['state'], string>> = {
  starting: '启动中',
  running: '运行中',
  stopped: '已停止',
  error: '异常',
  partial: '部分异常',
  empty: '无进程',
  unknown: '未知',
}

/** What a job is doing, for the progress line. */
const JOB_LABEL: Readonly<Record<MatchJobView['kind'], string>> = {
  register: '注册对局',
  start: '启动对局',
  stop: '停止对局',
  reset: '重置对局',
}

/** Identity text — a path, a match id, a key — reads as code in a row. */
const CODE: CSSProperties = {
  fontFamily: 'ui-monospace, monospace', fontSize: 12, wordBreak: 'break-all',
}

/** A status chip's palette for a match or a seat state. */
function stateTone(state: string): TagTone {
  if (state === 'running') return 'success'
  if (state === 'starting') return 'info'
  if (state === 'error') return 'danger'
  if (state === 'partial') return 'warning'
  return 'neutral'
}

/** The state dot a job line shows. */
function jobDot(job: MatchJobView): 'done' | 'ongoing' | 'error' {
  if (job.state === 'running') return 'ongoing'
  return job.state === 'failed' ? 'error' : 'done'
}

/** Readable text for anything a request may throw. */
function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause)
}

/** Cut an id down to what fits a row; the full value stays in the title and the clipboard. */
function shortId(id: string): string {
  return id.length <= 16 ? id : `${id.slice(0, 10)}…${id.slice(-4)}`
}

/** One `label: value` row matching the configuration section. */
function Row({ label, children }: { label: string, children: ReactNode }) {
  return (
    <div style={{ display: 'flex', gap: 8, padding: '1px 0', alignItems: 'baseline', flexWrap: 'wrap' }}>
      <span style={{ minWidth: 72, flex: '0 0 auto', fontSize: 12, opacity: 0.6 }}>{label}</span>
      <span style={{ minWidth: 0, fontSize: 12, wordBreak: 'break-all' }}>{children}</span>
    </div>
  )
}

/** A titled block, the same shape the configuration section uses. */
function Card({ title, hint, children }: { title: string, hint?: string, children: ReactNode }) {
  return (
    <section style={{
      border: '1px solid rgba(128,128,128,0.25)', borderRadius: 10,
      padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 8,
    }}>
      <h3 style={{ margin: 0, fontSize: 13, fontWeight: 600 }}>{title}</h3>
      {hint === undefined ? null : <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>{hint}</p>}
      {children}
    </section>
  )
}

/** Component props injected by the settings-section registration. */
export interface MatchPanelProps {
  rpc: ClientRpc
}

/**
 * The match section.
 *
 * State is the host's status snapshot plus what the panel itself remembers: the
 * match a person picked, the seat keys last read, and the flash on a copy
 * button. Nothing derived from the game is cached across a read, because the
 * host is the only authority on whether a process is alive.
 * @param props - injected RPC face.
 * @returns the section.
 */
export function MatchPanel({ rpc }: MatchPanelProps) {
  const [status, setStatus] = useState<MatchPanelStatus | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [keysError, setKeysError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [picked, setPicked] = useState<string | null>(null)
  const [seats, setSeats] = useState<MatchSeatKeyView[] | null>(null)
  const [keysLoading, setKeysLoading] = useState(false)
  const [keysRevision, setKeysRevision] = useState(0)
  const [stopFailed, setStopFailed] = useState(false)
  const [flash, setFlash] = useState<{ token: string, ok: boolean } | null>(null)
  const flashTimer = useRef<number | null>(null)
  const keyRequest = useRef<string | null>(null)
  const settledJob = useRef<string | null>(null)

  const matches = status?.matches ?? []
  const match = matches.find(candidate => candidate.id === picked) ?? matches[0] ?? null
  const matchId = match?.id ?? null
  const job = status?.job ?? null
  const jobRunning = job?.state === 'running'

  // A running job, a live match, or a lost MCP child is a reason to keep
  // reading the host; an idle section must not poll.
  const polling = jobRunning || matches.some(candidate => candidate.running)
    || status?.mcp === 'unavailable'

  const copy = useCallback(async (token: string, text: string) => {
    const ok = await writeClipboard(text)
    setFlash({ token, ok })
    if (flashTimer.current !== null) window.clearTimeout(flashTimer.current)
    flashTimer.current = window.setTimeout(() => { setFlash(null) }, 1500)
  }, [])

  useEffect(() => () => {
    if (flashTimer.current !== null) window.clearTimeout(flashTimer.current)
  }, [])

  /** Copy-button label while its own flash lasts. */
  const copyLabel = (token: string): string => {
    if (flash?.token !== token) return '复制'
    return flash.ok ? '已复制' : '复制失败'
  }

  const adopt = useCallback((reply: { ok: boolean, value?: unknown, error?: { message?: string } }) => {
    if (!reply.ok) {
      setLoadError(reply.error?.message ?? '读取对局状态失败')
      return
    }
    setStatus(reply.value as MatchPanelStatus)
    setLoadError(null)
  }, [])

  const load = useCallback(async () => {
    try {
      adopt(await rpc.call('/api', STATUS_METHOD, {}, AbortSignal.timeout(REQUEST_TIMEOUT_MS)))
    } catch (cause: unknown) {
      setLoadError(errorText(cause))
    }
  }, [adopt, rpc])

  useEffect(() => {
    let alive = true
    void load().finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [load])

  useEffect(() => {
    if (!polling) return undefined
    let alive = true
    let reading = false
    const timer = window.setInterval(() => {
      if (reading) return
      reading = true
      void rpc.call('/api', STATUS_METHOD, {}, AbortSignal.timeout(REQUEST_TIMEOUT_MS)).then((reply) => {
        if (alive) adopt(reply)
      }).catch(() => {
        // A transient poll failure keeps the last real snapshot: inventing
        // "the match stopped" from one missed read would be a false report.
      }).finally(() => { reading = false })
    }, jobRunning ? POLL_MS : POLL_IDLE_MS)
    return () => { alive = false; window.clearInterval(timer) }
  }, [adopt, jobRunning, polling, rpc])

  /**
   * Read one match's seat keys. A reply that arrives after the panel asked for
   * a different match is dropped rather than drawn under the wrong header.
   * @param id - the match whose keys to read.
   */
  const loadKeys = useCallback(async (id: string) => {
    keyRequest.current = id
    setKeysLoading(true)
    try {
      const reply = await rpc.call('/api', KEYS_METHOD, { match: id }, AbortSignal.timeout(REQUEST_TIMEOUT_MS))
      if (keyRequest.current !== id) return
      if (!reply?.ok) {
        setKeysError(reply?.error?.message ?? '读取席位密钥失败')
        setSeats(null)
        return
      }
      const value = reply.value as MatchKeysView
      setSeats(Array.isArray(value.seats) ? value.seats : [])
      setKeysError(null)
    } catch (cause: unknown) {
      if (keyRequest.current === id) {
        setKeysError(errorText(cause))
        setSeats(null)
      }
    } finally {
      if (keyRequest.current === id) setKeysLoading(false)
    }
  }, [rpc])

  // Keys belong to the match on screen: read them when it appears or changes,
  // and again whenever an action may have rotated them. While a lifecycle job
  // runs the MCP server executes calls one at a time, so a key read would only
  // queue behind it; the settled-job effect below re-reads once it finishes.
  useEffect(() => {
    if (matchId === null) {
      keyRequest.current = null
      setSeats(null)
      setKeysError(null)
      return
    }
    if (jobRunning) return
    void loadKeys(matchId)
  }, [jobRunning, keysRevision, loadKeys, matchId])

  // A registration or a stop settles the binding table, so the keys read when
  // the job started can be out of date; read them once more when it settles.
  // The status read when the job was accepted usually ran while it was still
  // running and returned the cached matches, so reload them here as well.
  useEffect(() => {
    const state = job?.state ?? null
    const previous = settledJob.current
    settledJob.current = state
    if (previous === 'running' && state !== null && state !== 'running') {
      // The action's immediate notice duplicates the job card; once the card
      // (or the match rows) carry the result it would only go stale.
      setNotice(null)
      setKeysRevision(revision => revision + 1)
      void load()
    }
  }, [job, load])

  /**
   * Run one action, report why it was refused, then re-read the status. The
   * seat keys are re-read when the job settles, since that is when the host has
   * a new binding table to report.
   * @param method - the endpoint.
   * @param payload - its payload.
   * @param accepted - what to do once the host accepted the job.
   * @returns whether the host accepted it.
   */
  const act = useCallback(async (
    method: string, payload: unknown, accepted: () => void,
  ): Promise<boolean> => {
    setBusy(true)
    setActionError(null)
    setNotice(null)
    try {
      const reply = await rpc.call('/api', method, payload, AbortSignal.timeout(REQUEST_TIMEOUT_MS))
      if (!reply?.ok) {
        setActionError(reply?.error?.message ?? '请求失败')
        return false
      }
      accepted()
      await load()
      return true
    } catch (cause: unknown) {
      setActionError(errorText(cause))
      return false
    } finally {
      setBusy(false)
    }
  }, [load, rpc])

  const registerMatch = useCallback(async () => {
    const ok = await act(REGISTER_METHOD, {}, () => { setPicked(null) })
    setStopFailed(false)
    setNotice(ok ? '已开始注册对局' : null)
  }, [act])

  const startMatch = useCallback(async () => {
    if (matchId === null) return
    const ok = await act(START_METHOD, { match: matchId }, () => { setStopFailed(false) })
    setNotice(ok ? '已开始启动对局' : null)
  }, [act, matchId])

  /**
   * Ask the host to close the match.
   * @param force - skip the graceful game-side close and terminate instead.
   */
  const stopMatch = useCallback(async (force: boolean) => {
    if (matchId === null) return
    if (force && !window.confirm('强制停止会直接结束游戏进程，未保存的对局进度会丢失。继续？')) return
    const ok = await act(STOP_METHOD, { match: matchId, force }, () => { setStopFailed(false) })
    setStopFailed(!ok)
    setNotice(ok ? '已开始停止对局' : null)
  }, [act, matchId])

  /**
   * Drop every registered match and register the saved configuration again.
   * The job stops running games first, so this is the escape hatch for a stale
   * registration after re-preparing the game directories.
   */
  const resetMatch = useCallback(async () => {
    if (matches.length === 0) return
    if (!window.confirm('重置会结束所有已注册对局（启动的游戏会被关闭）、'
      + '作废全部席位密钥，并按当前配置重新注册。继续？')) return
    const ok = await act(RESET_METHOD, {}, () => {
      setStopFailed(false)
      setPicked(null)
    })
    setNotice(ok ? '已开始重置并重新注册对局' : null)
  }, [act, matches.length])

  const config = status?.config ?? null
  // A corrupt file is not an absent one: registering would fail with the same
  // parse error, so the panel refuses locally and shows the reason instead.
  const configReady = config?.exists === true && config.parseError === null
  const actionsLocked = busy || jobRunning
  const live = match !== null && (match.running || match.state === 'starting' || match.state === 'partial')
  const banner = actionError ?? keysError ?? loadError
  const errorInk: CSSProperties = { margin: 0, color: '#e5484d', fontSize: 12 }
  const noticeInk: CSSProperties = { margin: 0, color: '#30a46c', fontSize: 12 }
  const cell: CSSProperties = { padding: '3px 6px', textAlign: 'left', verticalAlign: 'top', fontSize: 12 }
  const head: CSSProperties = { ...cell, fontWeight: 500, opacity: 0.7 }

  /** The key cell of one seat; the tool omits a key it no longer holds. */
  const keyCell = (seat: MatchSeatView): ReactNode => {
    const entry = seats?.find(candidate => candidate.index === seat.index)
    const key = entry?.key
    if (key === undefined || key === '') {
      return <span style={{ opacity: 0.6 }}>{keysLoading ? '读取中…' : '—'}</span>
    }
    const token = `key:${seat.index}`
    return (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <code style={CODE}>{key}</code>
        <Button variant="ghost" size="sm" onClick={() => { void copy(token, key) }}>{copyLabel(token)}</Button>
      </span>
    )
  }

  return (
    <section style={{ display: 'flex', flexDirection: 'column', gap: 14, fontSize: 13, maxWidth: 900 }}>
      <header style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
        <h2 style={{ margin: 0, fontSize: 16, fontWeight: 600 }}>对局</h2>
        <span style={{ fontSize: 12, opacity: 0.65 }}>
          {status === null
            ? loading ? '读取中…' : '未读取到状态'
            : status.config.exists
              ? `${status.config.map ?? '未选择地图'} · ${status.config.players} 名玩家`
              : '配置文件不存在'}
        </span>
        <Button
          variant="ghost"
          size="sm"
          disabled={busy}
          onClick={() => { void load(); setKeysRevision(revision => revision + 1) }}
        >
          {busy ? '处理中…' : '刷新'}
        </Button>
      </header>

      <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>
        在这里注册、启动和停止对局。席位密钥是 Agent 用 connect_seat 接管席位的能力凭证，只会交给对应席位的 Agent。
      </p>

      {banner !== null && <p role="alert" style={errorInk}>{banner}</p>}
      {notice !== null && <p style={noticeInk}>{notice}</p>}

      <Card title="配置">
        <Row label="配置文件">{config === null ? '读取中…' : <code style={CODE}>{config.path}</code>}</Row>
        {config !== null && (
          <>
            <Row label="地图">{config.map ?? '未选择'}</Row>
            <Row label="玩家">{config.players} 名</Row>
          </>
        )}
        {config !== null && !config.exists && (
          <p style={{ margin: 0, fontSize: 12, color: '#e5484d' }}>
            找不到配置文件。请先在「RA2YR 配置」里填写路径、座位表与地图，保存并准备游戏，再回到这里注册对局。
          </p>
        )}
        {config !== null && config.exists && config.parseError !== null && (
          <p style={{ margin: 0, fontSize: 12, color: '#e5484d' }}>
            配置文件无法解析：{config.parseError}
          </p>
        )}
      </Card>

      {status?.mcp === 'unavailable' && (
        <p role="alert" style={errorInk}>
          MCP 连接暂不可用，正在重试{status.mcpError === undefined || status.mcpError === ''
            ? '' : `：${status.mcpError}`}
        </p>
      )}

      {(jobRunning || job?.state === 'failed') && job !== null && (
        <Card title={job.state === 'failed' ? '上次操作失败' : '后台任务'}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12 }}>
            <StateDot state={jobDot(job)} />
            <span>
              {job.message === undefined || job.message === ''
                ? `${JOB_LABEL[job.kind]}${job.state === 'running' ? '进行中…' : '失败'}`
                : job.message}
            </span>
          </div>
        </Card>
      )}

      {status !== null && matches.length === 0 && (
        <Card title="对局" hint="还没有注册对局。注册会校验每个席位目录、端口与共享对局参数；注册（或停止后重新注册）会重新生成席位密钥，已分发出去的会失效。">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Button
              variant="primary"
              size="sm"
              disabled={actionsLocked || !configReady}
              onClick={() => { void registerMatch() }}
            >
              {jobRunning && job?.kind === 'register' ? '注册中…' : '注册对局'}
            </Button>
            {!configReady && <span style={{ fontSize: 12, opacity: 0.6 }}>先完成配置与准备才能注册。</span>}
          </div>
        </Card>
      )}

      {match !== null && (
        <Card title={match.name === '' ? '对局' : match.name}>
          {matches.length > 1 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {matches.map(candidate => (
                <Button
                  key={candidate.id}
                  variant={candidate.id === match.id ? 'primary' : 'outline'}
                  size="sm"
                  onClick={() => { setPicked(candidate.id); setStopFailed(false) }}
                >
                  {candidate.name === '' ? shortId(candidate.id) : candidate.name}
                </Button>
              ))}
            </div>
          )}

          <Row label="对局 ID">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <code style={CODE} title={match.id}>{shortId(match.id)}</code>
              <Button variant="ghost" size="sm" onClick={() => { void copy('match', match.id) }}>{copyLabel('match')}</Button>
            </span>
          </Row>
          <Row label="状态">
            <Tag tone={stateTone(match.state)}>{MATCH_STATE_LABEL[match.state]}</Tag>
          </Row>

          {match.seats.length === 0
            ? <p style={{ margin: 0, fontSize: 12, opacity: 0.6 }}>这场对局没有席位。</p>
            : (
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                  <thead>
                    <tr>
                      {['席位', '名称', '端口', '绑定', '进程', '密钥'].map(label => (
                        <th key={label} style={head}>{label}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {match.seats.map(seat => (
                      <tr key={seat.index}>
                        <td style={cell}>{seat.index}</td>
                        <td style={cell}>{seat.name === '' ? '—' : seat.name}</td>
                        <td style={cell}>{seat.port}</td>
                        <td style={cell}>
                          {seat.bound ? '已绑定' : '未绑定'}
                        </td>
                        <td style={cell}>
                          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                            <Tag tone={stateTone(seat.state)}>{SEAT_STATE_LABEL[seat.state]}</Tag>
                            {seat.message === undefined || seat.message === '' ? null : (
                              <span style={{ opacity: 0.6 }}>{seat.message}</span>
                            )}
                          </span>
                        </td>
                        <td style={cell}>{keyCell(seat)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {live
              ? (
                  <>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={actionsLocked}
                      onClick={() => { void stopMatch(false) }}
                    >
                      {jobRunning && job?.kind === 'stop' ? '停止中…' : '停止'}
                    </Button>
                    {(stopFailed || live) && (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={actionsLocked}
                        onClick={() => { void stopMatch(true) }}
                      >
                        强制停止
                      </Button>
                    )}
                    {jobRunning && job?.kind === 'start' && (
                      <span style={{ fontSize: 12, opacity: 0.6 }}>
                        启动进行中，MCP 顺序执行，无法中断；结束后可再停止。
                      </span>
                    )}
                  </>
                )
              : (
                  <Button
                    variant="primary"
                    size="sm"
                    disabled={actionsLocked || !configReady}
                    onClick={() => { void startMatch() }}
                  >
                    {jobRunning && job?.kind === 'start' ? '启动中…' : '启动'}
                  </Button>
                )}
            <Button
              variant="outline"
              size="sm"
              disabled={actionsLocked || !configReady}
              onClick={() => { void resetMatch() }}
            >
              {jobRunning && job?.kind === 'reset' ? '重置中…' : '重置注册'}
            </Button>
            <span style={{ fontSize: 12, opacity: 0.6 }}>
              {live
                ? stopFailed ? '礼貌关闭失败时可以强制终止进程。' : '停止会先请求游戏自行退出，超时后再终止。'
                : '启动会依次拉起每个席位的游戏进程。'}
            </span>
          </div>

          <div style={{
            display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap',
            borderTop: '1px solid rgba(128,128,128,0.2)', paddingTop: 8,
          }}>
            <Button
              variant="ghost"
              size="sm"
              disabled={keysLoading || busy}
              onClick={() => { setKeysRevision(revision => revision + 1) }}
            >
              {keysLoading ? '读取中…' : '重新读取密钥'}
            </Button>
            <span style={{ fontSize: 12, opacity: 0.6 }}>
              {keysLoading
                ? '正在读取席位密钥…'
                : seats === null
                  ? '密钥读取失败时上方会给出原因。'
                  : `${seats.length} 个席位密钥已读取；复制后只交给该席位的 Agent。`}
            </span>
          </div>
        </Card>
      )}
    </section>
  )
}
