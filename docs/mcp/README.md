# MCP 服务

stdio MCP 服务发布固定 11 个工具：6 个生命周期工具、`game_python`，以及 4 个内部运行控制工具（`game_python_start`、`game_python_read`、`game_python_cancel`、`game_python_current`）。游戏操作统一通过 [`game_python`](game-python.md) 的隔离 worker 调用受控 `game` API；不再发布独立的游戏操作工具，也没有部署级工具开关。

生命周期工具由 [catalog.py](../../src/ra2yr_agent/mcp/catalog.py) 的 `LIFECYCLE_TOOLS` 维护，`game_python` 与 4 个运行控制工具由 `SYSTEM_TOOLS` 维护；`EnginePort` 只被调用，本身不产生工具。MCP 服务仍定义 6 个生命周期工具，因为 DSH 插件面板（由人操作）通过 MCP 驱动注册、启停、列对局与读钥匙；对战 Agent 预设只发布 `connect_seat`，`game_python` 由 DSH 适配器以同名工具发布（见 [game_python 工具](game-python.md)）。能力语义、返回结构和错误约定见 [game_python API](../engine/ui/game-python-api.md)，传输层行为见本页。

## 工具来源

| 来源 | 说明 |
| --- | --- |
| 生命周期工具 | 6 个：`register_match`、`get_seat_keys`、`list_matches`、`start_match`、`stop_match`、`connect_seat`；始终注册，其中只有 `connect_seat` 发布给对战预设 |
| `game_python` | 每个 run 使用独立 worker 执行 Python；DSH 预设由适配器发布同名工具；非 DSH 客户端用本服务的同步版本 |
| 运行控制工具 | 4 个：`game_python_start`、`game_python_read`、`game_python_cancel`、`game_python_current`；供 DSH 适配器管理工作台后台作业，不发布给对战预设 |

参数与位置见[游戏进程生命周期接口](../runtime/game-process.md)与 [game_python 工具](game-python.md)。

## 传输约定

- JSON-RPC 2.0 over stdio，一行一条消息；stdout 只放协议消息，调试信息走 stderr。
- 成功结果的 `content[0].text` 是压缩 JSON；record 结果另带同值的 `structuredContent`，list/scalar 结果只保证文本。
- 未知工具、未知参数与缺少必填参数直接报工具错误，不静默忽略。
- 工具调用失败统一为 `isError: true`，`content[0].text` 给可读原因；这不是任务执行结果。
- 同步 `game_python` 的脚本异常或超时也在结构化结果的 `status` 中体现，失败时 `isError: true`；脚本异常不自动重试。
- 运行控制工具的控制错误（`run_limit`、`run_unknown`、`seat_closed`、参数错误）为 `isError: true`；而 `game_python_read` 返回的脚本终态（`status` 为 `error`/`timeout`/`cancelled`）是数据，不是控制调用失败。
- 服务源码改动后需重启 MCP 子进程，客户端才会看到新的工具。
- 标准输入关闭（客户端退出）与前台 Ctrl+C 都是正常停止：进程安静退出，运行循环在退出前关闭引擎端口与 worker，不打印 traceback。

## 错误语义

| 情况 | 表现 |
| --- | --- |
| 未知工具、未知参数、缺少必填参数 | `isError: true`，可读原因 |
| 参数类型或范围不合法 | `isError: true`，可读原因 |
| 未进入对局 | `isError: true`，例如需要先开始一局 |
| 游戏没有在运行 | `isError: true`；先 `connect_seat` 绑定席位 |
| 下令回执缺失或超时 | `isError: true`，说明提交结果未知，不应自动重试 |
| 连接已退役 | `isError: true`；重新 `connect_seat` 或检查席位绑定 |

席位与连接错误在 `structuredContent` 中返回稳定字段：`code`、`retryable`、`action`，并附可得的 `match_id`、`seat_id`、`seat_index`。`seat_taken_over` 不可重试，应向用户索取新钥匙；`game_disconnected` 可重试，重连后再次调用。

工具错误不会伪装成空对局或任务执行结果。

## 进程与连接工具

参数、返回与限制见[游戏进程生命周期接口](../runtime/game-process.md)。席位进程状态由服务端监视器统一轮询并缓存，`list_matches` 与 `connect_seat` 的就绪判断读取同一状态源；检测到席位从运行变为停止时，该席位持有者的后台 `game_python` 运行会被取消。

## 事件通知

服务把每个席位的原始游戏事件送入会话级事件账本；模型在 `game_python` 中用 `game.events.subscribe` 订阅、用 `game.events.poll` 按游标读取、用 `game.callbacks.register` 为事件注册工作区脚本（命中时在独立 worker 中运行）、用 `game.notify` 主动通知。命中订阅或主动通知时，服务走 MCP 的 `notifications/message`，`logger` 为 `ra2yr.notices`；事件账本本身不会自动唤醒模型。`game.notify(..., urgent=True)` 会请求宿主立即提醒；当前 DSH 宿主会取消当前模型回合并立即投递，可能打断工具调用，普通事件应保持默认 `urgent=False`。事件订阅与回调注册可在 `connect_seat` 前完成：把注册语句保存在工作区脚本中，准备阶段用 `game_python(file=...)` 执行；注册状态只在当前 MCP 进程内按会话保存，MCP 重启或新会话后需重跑脚本。事件的产生、字段与覆盖范围见[事件推送](../engine/events.md)。

## 事件时间线

每个 `connect_seat` 成功后的席位绑定周期还会把原始游戏事件写入会话工作区的 `events/<capture_id>.jsonl`。时间线由 MCP 服务在事件入口直接写入，独立于订阅、回调和内存事件账本，不会自动唤醒模型或新增工具；重绑、席位接管、对局清理和服务关闭会结束当前文件。文件位置、记录格式、完整性与读取方式见[事件时间线](event-timeline.md)。

## 端到端测试

真实 MCP 进程、对局生命周期与 `game_python` 的联调见[端到端测试](e2e-testing.md)。
