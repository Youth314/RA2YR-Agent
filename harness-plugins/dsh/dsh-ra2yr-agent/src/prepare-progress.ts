/** Browser-safe preparation phases and the stdout progress protocol. */
export const PREPARE_STEP_INFO = {
  inputs: { title: '校验准备输入', description: '检查配置、归档、源码和引擎产物。' },
  verify: { title: '校验现有游戏目录', description: '核对文件摘要和硬链接，保护已有文件。' },
  display: { title: '生成显示配置', description: '计算分辨率、窗口及显示后端配置。' },
  process_check: { title: '检查游戏进程', description: '确认目标游戏已关闭，无法确认时停止准备。' },
  deploy: { title: '部署游戏文件', description: '比较文件，只替换需要更新的内容。' },
  record: { title: '写入准备清单', description: '记录文件摘要与来源，供下次校验使用。' },
} as const

export const PREPARE_DETAIL_LABELS = {
  vendor: '正在核验源码与来源信息',
  scan_resources: '正在发现游戏资源文件',
} as const

export type PrepareStepId = keyof typeof PREPARE_STEP_INFO
export type PrepareDetailId = keyof typeof PREPARE_DETAIL_LABELS
export type PrepareStepState = 'pending' | 'running' | 'succeeded' | 'failed'
export interface PrepareStep {
  id: PrepareStepId
  state: PrepareStepState
  durationMs: number | null
}
export interface PrepareProgress {
  steps: PrepareStep[]
  detail: PrepareDetailId | null
}

/** Only list work that this mode performs; settings-only updates omit full verification. */
export function prepareStageOrder(mode: 'create' | 'update', scope: 'full' | 'spawn' = 'full'): PrepareStepId[] {
  if (mode === 'create') return ['inputs', 'process_check', 'display', 'deploy', 'record']
  return scope === 'spawn'
    ? ['inputs', 'display', 'process_check', 'deploy', 'record']
    : ['inputs', 'verify', 'display', 'process_check', 'deploy', 'record']
}

/** Consume a bounded line stream without treating arbitrary log text as progress. */
export class PrepareProgressTracker {
  #pending = ''
  #discardLine = false
  #progress: PrepareProgress

  constructor(stages: readonly PrepareStepId[] = []) {
    this.#progress = { steps: stages.map(id => ({ id, state: 'pending', durationMs: null })), detail: null }
  }

  snapshot(): PrepareProgress { return this.#progress }

  push(chunk: string): void {
    for (const character of chunk) {
      if (character === '\n') {
        if (!this.#discardLine) this.#line(this.#pending.replace(/\r$/, ''))
        this.#pending = ''
        this.#discardLine = false
      } else if (!this.#discardLine) {
        if (this.#pending.length >= 512) {
          this.#pending = ''
          this.#discardLine = true
        } else this.#pending += character
      }
    }
  }

  finish(state: 'succeeded' | 'failed' | 'timeout'): PrepareProgress {
    if (this.#pending !== '' && !this.#discardLine) this.#line(this.#pending.replace(/\r$/, ''))
    this.#pending = ''
    this.#discardLine = false
    this.#progress = {
      steps: this.#progress.steps.map(step => step.state === 'running' && state !== 'succeeded'
        ? { ...step, state: 'failed' } : step),
      detail: null,
    }
    return this.#progress
  }

  #line(line: string): void {
    const event = /^Progress: ([a-z_]+)=(running|succeeded|failed)$/.exec(line)
    if (event !== null) {
      const id = event[1]!
      const state = event[2] as 'running' | 'succeeded' | 'failed'
      if (id === 'vendor' || id === 'scan_resources') {
        if (this.#progress.steps.some(step => step.id === 'inputs' && step.state === 'running')) {
          this.#progress = { ...this.#progress,
            detail: state === 'running' ? id : this.#progress.detail === id ? null : this.#progress.detail }
        }
        return
      }
      this.#progress = { ...this.#progress,
        detail: id === 'inputs' && state !== 'running' ? null : this.#progress.detail,
        steps: this.#progress.steps.map(step => {
        if (step.id !== id || step.state === 'succeeded' || step.state === 'failed') return step
        if (state !== 'running' && step.state !== 'running') return step
        return { ...step, state }
      }) }
      return
    }
    const timing = /^Timing: ([a-z_]+)=(\d+) ms$/.exec(line)
    if (timing !== null) {
      const durationMs = Number(timing[2])
      if (!Number.isSafeInteger(durationMs)) return
      this.#progress = { ...this.#progress, steps: this.#progress.steps.map(step =>
        step.id === timing[1] && step.state === 'running' ? { ...step, durationMs } : step) }
    }
  }
}
