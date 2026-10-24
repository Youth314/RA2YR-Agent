# dsh-ra2yr-agent

DSH bundle that connects the RA2YR MCP server and delivers its events to the game agent.

## 为什么需要它

原版 `@deepseek-ai/dsh-mcp-client` 把 SDK 的 `Client` 藏在内部，只暴露 `resources` 与 `instructions()`，因此插件拿不到 `notifications/message`。本包自己持有一条连接，工具注册仍复用公开的 `createMcpToolDefinition`，模型看到的工具名与 schema 不变。

## 配置

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `serverName` | 必填 | 工具命名空间，也是事件过滤依据 |
| `transport` | `stdio` | `stdio` 或 `streamable-http` |
| `command` / `args` / `env` / `cwd` | — | stdio 传输的子进程参数 |
| `url` / `headers` | — | Streamable HTTP 传输 |
| `toolCallTimeoutMs` | 60000 | 单次工具调用超时 |
| `maxPending` | 32 | 队列上限，达到即立即投递 |
| `targetSession` | `''` | 投递目标；空则按挂载工具发现，多会话时建议显式指定 |

## 投递策略

事件信封来自服务端通知的 `params.data`：`{event, frame, data, interrupt}`。

| 条件 | 动作 |
| --- | --- |
| 目标 Agent 空闲 | `followup`，开新轮次 |
| `interrupt: true` | `cancel({kind:'user'}, {keepInbox:true})` → `followup` |
| 队列达到 `maxPending` | 同上，强制投递 |
| 运行中且非打断 | 入队；在 `agent/pre-step` 一次性注入并清空 |
| 运行中转空闲 | 队列非空则 `followup` |

同名事件合并为一条，计数累加，最多保留 8 个样本 payload。

## 目标会话

`targetSession` 为空时按发现规则选择：唯一挂着 `mcp__<serverName>__*` 工具的顶层会话，或其中唯一的空闲会话。发现不到时事件留在队列里，每秒重试一次，30 次后告警——不会外溢到其他会话。

同时开着多个会话时请显式配置 `targetSession`：发现逻辑在候选多于一个时会放弃，事件只能等目标出现。

## 限制

- 不实现断线重连：连接断开后需重载插件。
- 不代理 MCP resources：本服务当前不提供资源。
- 事件不持久化：插件未加载时发出的通知会丢失。

## 开发

```sh
npm run typecheck   # tsc --noEmit
npm run build       # 产出 lib/
```

`lib/` 随包提交，因为 `link:` 安装不会执行构建脚本。
