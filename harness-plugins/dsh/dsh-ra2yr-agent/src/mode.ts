/**
 * Review mode: what a finished battle session is granted, and what it is told.
 *
 * A preset cannot change mid-conversation, so the same Agent is switched by
 * lifting its tool mask instead: the harness sees the additions, reports them
 * for the next request, and the model keeps its history. The mode statement
 * travels as a required runtime context — it is appended after retained history
 * — so switching does not rewrite the cached system-prompt prefix.
 *
 * @module dsh-ra2yr-agent/mode
 */

import type { Agent } from '@deepseek-ai/dsh-agent'
import type { Context } from '@deepseek-ai/cordis'
import { createUserMessage } from '@deepseek-ai/dsh-llm'
import type {} from '@deepseek-ai/dsh-system-prompt'

declare module '@deepseek-ai/dsh-llm' {
  interface MessageSourceMap {
    /** The mode switch announced to one Agent. */
    'ra2yr-mode': {
      readonly kind: 'ra2yr-mode'
      readonly mode: 'review' | 'battle'
    }
  }
}

/** Runtime-context slot; sits beside the approval policy's entry. */
export const MODE_CONTEXT_NAME = 'ra2yr:mode'

/** Ascending position among runtime contexts. */
export const MODE_CONTEXT_ORDER = 118

/** Rendered on every request while the Agent stays in review mode. */
function reviewContext(cwd: string | undefined): string {
  const base = '当前处于复盘模式：游戏工具不可用，文件、命令与 skill 工具可用。'
  // The battle preset suppresses the working-directory snapshot, so the review
  // context has to carry it: edits are relative to this directory.
  return cwd === undefined ? base : `${base}\n工作目录：${cwd}`
}

/** Handed over once, when the switch happens. */
const REVIEW_NOTICE = `你已进入复盘模式：游戏工具已撤下，文件、命令与 skill 工具已可用。

工作方式：
- 先建分支再改文件，不要直接提交 main。
- 游戏知识写进 game-knowledge/，每条注明来源与适用版本。
- 新工具用 scripts/new_action.py 生成，补测试后运行 CI_DIFF_BASE=main ./scripts/check-ci.sh。
- 改 Python 代码不会立即生效，需要重启 MCP 服务进程。`

/** Handed over when the Agent is put back into battle mode. */
const BATTLE_NOTICE = '已回到对战模式：编辑工具已撤下，游戏工具恢复。'

/**
 * Announce the switch in the conversation.
 *
 * The message queues for the next model step, so it never interrupts a reply
 * that is already streaming.
 * @param agent - the Agent whose mode changed.
 * @param review - whether editing tools were just granted.
 */
export function announceMode(agent: Agent, review: boolean): void {
  agent.inject(createUserMessage({
    content: [{ type: 'text', text: review ? REVIEW_NOTICE : BATTLE_NOTICE }],
    source: { kind: 'ra2yr-mode', mode: review ? 'review' : 'battle' },
  }))
}

/**
 * Register the mode statement as required runtime context.
 * @param ctx - profile-root plugin context owning the registration.
 * @param isReview - whether one Agent currently holds the grant.
 */
export function registerModeContext(ctx: Context, isReview: (agent: Agent) => boolean): void {
  ctx.inject(['systemPrompt'], (scoped) => {
    scoped.systemPrompt.context({
      name: MODE_CONTEXT_NAME,
      order: MODE_CONTEXT_ORDER,
      // Required: the battle preset suppresses optional runtime context.
      required: true,
      text: (assembly) => {
        const agent = assembly.agent
        if (agent === undefined || !isReview(agent)) return ''
        return reviewContext(agent.session.header.cwd)
      },
    })
  })
}
