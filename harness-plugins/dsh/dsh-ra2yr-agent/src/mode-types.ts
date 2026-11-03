import type {} from '@deepseek-ai/dsh-session-projection/types'
import type {} from '@deepseek-ai/dsh-session/types'
import type {} from '@deepseek-ai/dsh-agent-preset-registry/types'

/** Durable mode intent and its last applied model-request boundary. */
export type Mode = 'battle' | 'review'

export interface ModeState {
  readonly selected: Mode
  readonly applied: Mode | null
}

export interface ModeProjection extends ModeState {
  readonly pending: boolean
}

declare module '@deepseek-ai/dsh-session/types' {
  interface PluginRecordMap {
    'plugin:ra2yr-mode/selected': { mode: Mode }
    'plugin:ra2yr-mode/applied': { mode: Mode }
  }
}

declare module '@deepseek-ai/dsh-session-projection/types' {
  interface SessionProjectionMap {
    ra2yrMode: ModeProjection
  }
  interface SessionProjectionStateMap {
    ra2yrMode: ModeState
  }
}
