# 约定

Action 的入参校验、返回值与错误类型统一按本页处理，避免每个 Action 各写一套。

## 返回值

- 所有 EnginePort 方法返回字典，可直接 `json.dumps`，不含 protobuf 对象、内存地址或可操作指针。
- 未知或不可用的字段用 `null`，不伪造 `0`、`false` 或空字符串。
- 列表字段没有值时是 `[]`，不是 `null`。

## 枚举

引擎枚举以 `{"value": 2, "name": "IN_GAME"}` 的形式出现，未知值为 `null`。需要比较时从 `ra2yr_agent.engine_port` 导入 `GameStage`、`Mission`、`Veterancy` 等 `IntEnum`，不要硬编码数字。

## 对象 ID

- `id` 只能来自 `query_units` 或 `query_buildings` 的返回，不要自行构造或跨会话沿用。
- ID 只在当前 `EnginePort` 实例内有效；进程重启、切局或帧号倒退后旧 ID 失效。
- `is_mine` 与可见性只是观测字段，不构成操作授权；下命令时会重新核对。

## 信标槽位

信标没有对象 ID，只有 `get_player_state().beacons[].slot`（每人 0–2）这一个句柄。槽位在信标存在期间稳定，删除后立即释放；按地图格指定只是便利写法，端口会先解析成槽位再下发。不要把槽位当作对象 ID 缓存到下一次对局。

## 刷新语义

- 观测类方法会自动探测帧号并在需要时刷新，Action 不必手动触发刷新。
- 同一帧内命中缓存时不会重新读取；资金、可见性或对象字段在同一帧内变化不会立即反映，要看到这类变化需要等到下一帧再查询。
- 写入类命令在下发前会强制刷新并重新核对对象身份。

## 错误

写入路径的边界错误使用 `ActionError`（`ValueError` 子类），带稳定 `code` 与 `retryable`；MCP 会把它映射成结构化 `ToolError`，模型可从 `structuredContent` 读取。

| code | 含义 | retryable | 下一步 |
| --- | --- | --- | --- |
| `invalid_arguments` | 参数类型、范围或组合非法 | false | 修正参数 |
| `not_in_game` | 尚未进入对局或本地玩家不存在 | true | 等待 `in_game` |
| `not_multiplayer` | 该能力只在联机对局存在（目前是信标） | false | 换用支持的模式或停止 |
| `beacon_limit` | 本机信标已达上限 3 个 | false | 先删掉一个 |
| `unsupported_house` | House 编号没有对应的信标槽位 | false | 停止 |
| `type_unavailable` | 类型当前不可生产（临时不可造，具体由引擎判定） | true | 查询可建造列表 |
| `target_unavailable` | 目标解析时已消失/不可见 | true | 重新观测目标 |
| `no_usable_units` | 批次内没有可接受命令的单位 | true | 重新查询单位 |
| `cell_unavailable` | 目标格在地图外或引擎拒绝放置 | true | 用 `place_query` 重选 |
| `command_failed` | 引擎拒绝或提交结果未知 | false | 不要盲目重试整批 |
| `cancelled` | 工具调用等待的实例被 `stop_action` 停止 | false | 确认是否要重新启动 |

- 校验顺序：MCP schema → Action `validate` → 引擎刷新 → in_game 门禁 → 对象/坐标解析 → 下发命令；
- 所有写命令统一要求 `stage == IN_GAME`；查询在 loading/ended 仍可读取；
- `validate` 在触达游戏前抛普通 `ValueError`（MCP 映射为 `invalid_arguments`），错误信息要说明期望形状；
- 回执只表示“已提交”：`requested`/`confirmed` 表示接受数量，`skipped` 列出批次内逐项原因（包括引擎执行时拒绝的源）；不要整批重发；
- 目标在刷新后解析，若已消失返回 `target_unavailable`；引擎执行时目标失效会让整条命令以 `command_failed` 失败；native 调用失败同样返回 `command_failed`，二者不能混为一谈；
- 同步 Action 在独立线程执行，`stop_action` 只能把它标记为 `cancelling`，已开始的线程不会被强行中断；结束后状态才变为 `cancelled`。异步 `run` 和后台 Action 会真正取消任务。
- 连接类错误仍可能表示提交结果未知，不自动重试同一条命令。

## 事件处理器

事件信封是 `{"event", "frame", "data", "interrupt"}`，`data` 来自游戏侧的 `Struct`，数值一律是浮点，需要整数语义时自行转换。通知只挑选必要字段，不要整包转发；字段白名单、紧急程度与覆盖边界见[事件推送](../engine/events.md)。
