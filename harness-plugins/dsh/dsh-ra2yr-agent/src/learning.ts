/** Learning workspace validation and mode boundaries, independent of the Host. */
import { lstatSync, readFileSync, realpathSync } from 'node:fs'
import { dirname, isAbsolute, join, resolve, sep } from 'node:path'

export type LearningWorkspace = { root: string; error?: never } | { root?: never; error: string }

/** Inspect only: activation must never initialize a user's HOME. */
export function learningWorkspace(env: NodeJS.ProcessEnv = process.env): LearningWorkspace {
  try {
    const home = env.RA2YR_AGENT_HOME
    if (!home || !isAbsolute(home) || home.includes('\0') || home.split(sep).includes('..')) {
      throw new Error('请设置合法的 RA2YR_AGENT_HOME 并显式初始化 learning 工作区')
    }
    const root = join(resolve(home), 'learning')
    for (let path = root;; path = dirname(path)) {
      const info = lstatSync(path)
      if (info.isSymbolicLink() || !info.isDirectory()) throw new Error('learning 及 HOME 路径必须为无符号链接的目录')
      if (dirname(path) === path) break
    }
    const marker = join(root, '.ra2yr-learning.json')
    if (!lstatSync(marker).isFile() || lstatSync(marker).isSymbolicLink()
        || JSON.stringify(JSON.parse(readFileSync(marker, 'utf8'))) !== '{"schema":1}') {
      throw new Error('learning 初始化标记无效')
    }
    for (const name of ['.git', 'actions', 'knowledge', 'tests']) {
      const info = lstatSync(join(root, name))
      if (!info.isDirectory() || info.isSymbolicLink()) throw new Error(`learning/${name} 必须为真实目录`)
    }
    return { root: realpathSync(root) }
  } catch (error) {
    return { error: `学习工作区不可用；请由用户显式运行 learning 初始化。${error instanceof Error ? error.message : String(error)}` }
  }
}

/** Read-only retrieval both roles may use. */
export const PLAYER_READ_TOOLS = new Set(['read', 'read_image', 'glob', 'grep'])

/** What the host adds to read the learning checkout and maintain it. */
export const HOST_MAINTENANCE_TOOLS = new Set([
  ...PLAYER_READ_TOOLS, 'write', 'edit', 'bash', 'skill', 'web_search', 'web_fetch',
])

/** Who is speaking: a player fights, a host manages matches and maintains the checkout. */
export type RoomRole = 'player' | 'host'

/** Dispatch backstop: scope masks do not constrain Agent-owned tools. */
export function roleToolDenial(name: string, args: unknown, role: RoomRole, toolPrefix: string): string | undefined {
  if (args !== null && typeof args === 'object'
      && ('sandbox_permissions' in args || 'justification' in args)) {
    return '学习会话禁止权限升级参数；写入边界固定为 learning，不能扩大。'
  }
  if (role === 'host') {
    return name.startsWith(toolPrefix) || HOST_MAINTENANCE_TOOLS.has(name)
      || name === 'send_message' || name === 'spawn_player'
      ? undefined : `主持模式禁止工具 ${name}；只允许对局管理、学习维护与通信。`
  }
  return name.startsWith(toolPrefix) || PLAYER_READ_TOOLS.has(name) || name === 'send_message'
    ? undefined : `玩家模式禁止工具 ${name}；写入、命令与联网由主持完成。`
}
