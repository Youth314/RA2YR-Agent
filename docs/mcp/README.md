# MCP 服务

stdio MCP 服务把 Action 发布成游戏工具，并额外提供 11 个生命周期工具。Action 工具的名字、描述、参数 schema、校验和实现由 Action 自带；生命周期工具由 [catalog.py](../../src/ra2yr_agent/mcp/catalog.py) 的 `LIFECYCLE_TOOLS` 维护，`EnginePort` 只被调用，本身不产生工具。

能力语义、返回结构和错误约定集中在 [Action 可调用的接口](../actions/interfaces.md)与[约定](../actions/conventions.md)，本页只写传输层行为。

## 工具来源

Action 工具清单以 [catalog.md](../actions/catalog.md) 为准；完整工具清单还要加上 [catalog.py](../../src/ra2yr_agent/mcp/catalog.py) 的 `LIFECYCLE_TOOLS`（11 个，参数与限制见[游戏进程生命周期接口](../runtime/game-process.md#生命周期工具全貌)）。

| 来源 | 说明 |
| --- | --- |
| Action（工具） | 出现在 `tools/list`，可被配置关闭 |
| Action（事件处理器） | 不进 `tools/list`，调用返回 unknown tool |
| 生命周期工具 | 11 个：单实例进程、连接、对局与席位工具；始终注册，其中单实例工具在多席位对局中不适用 |

启用配置只作用于 Action，见 [actions/README](../actions/README.md#配置开关)。

## 传输约定

- JSON-RPC 2.0 over stdio，一行一条消息；stdout 只放协议消息，调试信息走 stderr。
- 成功结果的 `content[0].text` 是压缩 JSON；record 结果另带同值的 `structuredContent`，list/scalar 结果只保证文本。
- 未知参数与缺少必填参数直接报工具错误，不静默忽略。
- 工具调用失败统一为 `isError: true`，`content[0].text` 给可读原因；这不是任务执行结果。
- 观测类工具返回的 `frame` 是本次观测帧号，连续调用可能跨帧，不能当作原子快照。
- 服务源码改动后需重启 MCP 子进程，客户端才会看到新的工具。
- 标准输入关闭（客户端退出）与前台 Ctrl+C 都是正常停止：进程安静退出，运行循环在退出前关闭引擎端口与工具目录，不打印 traceback。

## 错误语义

| 情况 | 表现 |
| --- | --- |
| 未知工具、未知参数、缺少必填参数 | `isError: true`，可读原因 |
| 参数类型或范围不合法 | `isError: true`，可读原因 |
| 未进入对局 | `isError: true`，例如需要先开始一局 |
| 游戏没有在运行 | `isError: true`；先 `connect_seat` 绑定席位 |
| 下令回执缺失或超时 | `isError: true`，说明提交结果未知，不应自动重试 |
| 连接已退役 | `isError: true`；重新 `connect_seat` 或检查席位绑定 |
| Action 被配置关闭 | `isError: true`，提示已被配置禁用 |

席位与连接错误在 `structuredContent` 中返回稳定字段：`code`、`retryable`、`action`，并附可得的 `match_id`、`seat_id`、`seat_index`。`seat_taken_over` 不可重试，应向主持索取新钥匙；`game_disconnected` 可重试，重连后再次调用。

工具错误不会伪装成空对局或任务执行结果。

## 进程与连接工具

参数、返回与限制见[游戏进程生命周期接口](../runtime/game-process.md)。

## 事件通知

服务发出的事件走 MCP 的 `notifications/message`，`logger` 为 `ra2yr.notices`。事件的产生、字段与覆盖范围见[事件推送](../engine/events.md)。

## 端到端测试

真实 MCP 进程、对局生命周期与 `game_python` 的联调见[端到端测试](e2e-testing.md)。
