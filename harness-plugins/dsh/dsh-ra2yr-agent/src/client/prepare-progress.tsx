/** Compact, event-driven preparation progress; never infer work from elapsed time. */
import type { CSSProperties, ReactNode } from 'react'
import { PREPARE_DETAIL_LABELS, PREPARE_STEP_INFO, type PrepareProgress } from '../prepare-progress'

const BLUE = '#3b82f6'
const GREEN = '#30a46c'
const RED = '#e5484d'
const MUTED_BORDER = 'rgba(128,128,128,0.25)'

const ANIMATIONS = `
@keyframes ra2yr-prepare-progress-spin-v1 { to { transform: rotate(360deg); } }
@keyframes ra2yr-prepare-progress-pulse-v1 { 50% { opacity: .45; } }
.ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-spinner-v1 {
  animation: ra2yr-prepare-progress-spin-v1 .85s linear infinite;
}
.ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-pulse-v1 {
  animation: ra2yr-prepare-progress-pulse-v1 1.8s ease-in-out infinite;
}
@media (prefers-reduced-motion: reduce) {
  .ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-spinner-v1,
  .ra2yr-prepare-progress-v1 .ra2yr-prepare-progress-pulse-v1 { animation: none; }
}
`

const badgeStyle: CSSProperties = {
  width: 22, height: 22, flex: '0 0 22px', borderRadius: '50%',
  display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
  border: `1px solid ${MUTED_BORDER}`, fontSize: 12, fontVariantNumeric: 'tabular-nums',
}

function Spinner(): ReactNode {
  return <span aria-hidden="true" className="ra2yr-prepare-progress-spinner-v1" style={{
    display: 'inline-block', width: 12, height: 12, boxSizing: 'border-box',
    border: '2px solid rgba(59,130,246,0.25)', borderTopColor: BLUE, borderRadius: '50%',
  }} />
}

/** Show only reported completed-phase timings, not a live timer or an estimate. */
function durationLabel(durationMs: number): string {
  if (durationMs < 1000) return `${durationMs} 毫秒`
  if (durationMs < 60_000) return `${(durationMs / 1000).toFixed(1)} 秒`
  return `${Math.floor(durationMs / 60_000)} 分 ${Math.floor(durationMs % 60_000 / 1000)} 秒`
}

export function PrepareProgressView({ progress, state }: {
  progress?: PrepareProgress | undefined
  state: string
}): ReactNode {
  const running = state === 'running'
  const terminal = !running && state !== 'idle'
  const failed = state === 'failed' || state === 'timeout'
  const steps = progress?.steps ?? []
  const completed = steps.filter(step => step.state === 'succeeded').length
  const active = steps.find(step => step.state === 'running')
  const failedStep = steps.find(step => step.state === 'failed')
  const current = failedStep ?? active
  const detail = running && active?.id === 'inputs' && progress?.detail != null
    ? PREPARE_DETAIL_LABELS[progress.detail] : null
  const outcome = running ? '正在准备' : state === 'succeeded' ? '准备完成'
    : state === 'timeout' ? '准备超时' : failed ? '准备失败'
      : state === 'idle' ? '尚未开始准备' : '准备已结束'
  const title = running && current !== undefined ? PREPARE_STEP_INFO[current.id].title : outcome
  const description = current !== undefined && (running || failed)
    ? PREPARE_STEP_INFO[current.id].description
    : running ? '等待脚本报告当前步骤，可在日志中查看执行输出。'
      : terminal ? '以下仅显示已报告的执行结果，不推断未报告步骤已完成。'
        : '开始准备后将在这里显示实际执行步骤。'
  const liveText = running
    ? `${outcome}：${title === outcome ? '等待步骤进度' : title}${detail === null ? '' : `，${detail}`}`
    : `${outcome}${failedStep === undefined ? '' : `：${PREPARE_STEP_INFO[failedStep.id].title}`}`

  return (
    <section className="ra2yr-prepare-progress-v1" aria-label="准备步骤" style={{
      border: `1px solid ${MUTED_BORDER}`, borderRadius: 10, padding: '12px 14px',
      display: 'flex', flexDirection: 'column', gap: 10, minWidth: 0, fontSize: 13,
    }}>
      <style>{ANIMATIONS}</style>
      <div role="status" aria-live="polite" aria-atomic="true" style={{
        display: 'flex', gap: 8, alignItems: 'center', color: failed ? RED : undefined,
      }}>
        {running ? <Spinner /> : <span aria-hidden="true" style={{
          color: state === 'succeeded' ? GREEN : failed ? RED : undefined,
        }}>{state === 'succeeded' ? '✓' : failed ? '×' : '·'}</span>}
        <span style={{ minWidth: 0, overflowWrap: 'anywhere', fontWeight: 600 }}>{liveText}</span>
      </div>
      <p style={{ margin: 0, opacity: 0.65, fontSize: 12, lineHeight: 1.5 }}>{description}</p>
      {steps.length === 0 ? (
        <p style={{ margin: 0, opacity: 0.65, fontSize: 12 }}>
          {running ? '当前脚本尚未提供步骤进度，任务仍在运行。'
            : terminal ? '当前任务未提供步骤进度，请查看任务结果与日志。' : '暂无步骤进度。'}
        </p>
      ) : (
        <>
          <div style={{ fontSize: 12, opacity: 0.7, fontVariantNumeric: 'tabular-nums' }}>
            已完成 {completed} / {steps.length} 步
          </div>
          <ol aria-label="实际准备步骤" style={{
            margin: 0, padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8,
          }}>
            {steps.map((step, index) => {
              const inFlight = running && step.state === 'running'
              const succeeded = step.state === 'succeeded'
              const stepFailed = step.state === 'failed'
              const stopped = terminal && step.state === 'running'
              const label = succeeded ? '已完成' : stepFailed ? '失败'
                : inFlight ? '进行中' : stopped ? '已结束，结果未报告'
                  : terminal ? '未执行 / 未报告' : '等待执行'
              const color = stepFailed ? RED : succeeded ? GREEN : inFlight ? BLUE : undefined
              const duration = (succeeded || stepFailed) && step.durationMs !== null
                && Number.isFinite(step.durationMs) && step.durationMs >= 0
                ? durationLabel(step.durationMs) : null
              return (
                <li key={step.id} aria-current={inFlight ? 'step' : undefined} style={{
                  display: 'flex', alignItems: 'flex-start', gap: 9, minWidth: 0,
                }}>
                  <span aria-hidden="true" style={{ ...badgeStyle, color }}>
                    {inFlight ? <Spinner /> : succeeded ? '✓' : stepFailed ? '×' : index + 1}
                  </span>
                  <div style={{ flex: 1, minWidth: 0, paddingTop: 2 }}>
                    <div style={{ display: 'flex', gap: '3px 10px', alignItems: 'baseline', flexWrap: 'wrap' }}>
                      <span style={{ fontWeight: inFlight ? 600 : 400, overflowWrap: 'anywhere' }}>
                        {PREPARE_STEP_INFO[step.id].title}
                      </span>
                      <span style={{ color, fontSize: 12, opacity: color === undefined ? 0.6 : 1 }}>{label}</span>
                      {duration !== null && <span style={{ fontSize: 12, opacity: 0.6 }}>耗时 {duration}</span>}
                    </div>
                    {inFlight && (
                      <p style={{ margin: '3px 0 0', fontSize: 12, opacity: 0.65, lineHeight: 1.5 }}>
                        {PREPARE_STEP_INFO[step.id].description}
                      </p>
                    )}
                    {inFlight && step.id === 'inputs' && detail !== null && (
                      <div style={{
                        marginTop: 5, paddingLeft: 9, borderLeft: `2px solid ${MUTED_BORDER}`,
                        fontSize: 12, lineHeight: 1.5, display: 'flex', gap: 6, alignItems: 'baseline',
                      }}>
                        <span aria-hidden="true" className="ra2yr-prepare-progress-pulse-v1" style={{ color: BLUE }}>●</span>
                        <span>{detail}</span>
                      </div>
                    )}
                  </div>
                </li>
              )
            })}
          </ol>
        </>
      )}
    </section>
  )
}
