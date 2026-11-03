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
import { learningWorkspace } from './learning.ts'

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
  const base = '当前处于复盘模式：游戏工具和派生会话不可用。仅允许显式的文件、命令、skill 与 send_message 工具。写入仍受原 read-only/workspace-write 策略限制；不得申请权限升级。learning 可写时，dev/ 引用的主项目及 learning 外部署配置仍只读。'
  // The battle preset suppresses the working-directory snapshot, so the review
  // context has to carry it: edits are relative to this directory.
  return cwd === undefined ? base : `${base}\n工作目录：${cwd}`
}

/** Handed over once, when the switch happens. */
const REVIEW_NOTICE = `你已进入复盘模式：游戏工具已撤下，文件、命令与 skill 工具已可用。

工作方式：
- 只在 RA2YR_AGENT_HOME/learning 的独立学习 Git 仓库建分支、修改与提交；不要修改主项目或部署 config，不要直接提交 main。
- 游戏知识写进 knowledge/，Action 写进 actions/，补充 tests/，先读工作区 AGENTS.md 和 ra2yr-learning-action skill。
- 新工具用 dev/new_action.py 生成，使用 dev/check_actions.py 校验；dev/project 是只读参考主项目的符号链接，不是写入入口。
- 扩展由 actions.json 显式列出；修改不会自动改变当前 MCP 目录，后续仅由用户重新启动 MCP 后加载。不要自行重启 Host 或发布。`

/** Handed over when the Agent is put back into battle mode. */
const BATTLE_NOTICE = '已回到对战模式：游戏工具恢复，可 read/read_image/glob/grep 检索学习知识与只读主项目；写入、bash 和 skill 已禁用。'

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
export function registerModeContext(ctx: Context, isReview: (agent: Agent) => boolean,
  isRoom: (agent: Agent) => boolean, cwdOf: (agent: Agent) => string): void {
  ctx.inject(['systemPrompt'], (scoped) => {
    scoped.systemPrompt.context({
      name: MODE_CONTEXT_NAME,
      order: MODE_CONTEXT_ORDER,
      // Required: the battle preset suppresses optional runtime context.
      required: true,
      text: (assembly) => {
        const agent = assembly.agent
        if (agent === undefined || !isRoom(agent)) return ''
        const workspace = learningWorkspace()
        if (workspace.error !== undefined) return workspace.error
        return isReview(agent) ? `${reviewContext(cwdOf(agent))}\n实际文件策略：${ctx.sandboxPolicy.resolve({ session: agent.session }).mode}；bash 若无可用强制沙箱会拒绝执行，不以 cwd 代替隔离。`
          : `当前处于对战模式：仅游戏、角色通信与 read/read_image/glob/grep 可用；禁止写入与命令执行。工作目录：${cwdOf(agent)}。知识在 knowledge/，dev/ 为只读主项目参考。`
      },
    })
  })
}
