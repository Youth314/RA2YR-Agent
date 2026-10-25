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

## 刷新语义

- 观测类方法会自动探测帧号并在需要时刷新，Action 不必手动调用 `refresh_state`。
- 同一帧内命中缓存时不会重新读取；资金、可见性或对象字段在同一帧内变化不会立即反映。需要同帧重试时用 `refresh_state(force=True)`。
- 写入类命令在下发前会强制刷新并重新核对对象身份。

## 错误

| 情况 | 异常 |
| --- | --- |
| 参数类型、范围或组合非法 | `ValueError` |
| 未进入对局、对象不存在或不可操作 | `ValueError` |
| 引擎拒绝、连接问题、回执缺失 | `RA2YRCppError` |

- `validate` 在触达游戏前抛 `ValueError`，错误信息要说明期望形状，不要只写「参数错误」。
- 不要把异常吞成空结果：失败必须让调用方看到。
- 连接类错误可能表示「提交结果未知」，不要自动重试同一条命令。

## 事件处理器

事件信封是 `{"event", "frame", "data", "interrupt"}`，`data` 来自游戏侧的 `Struct`，数值一律是浮点，需要整数语义时自行转换。通知只挑选必要字段，不要整包转发；字段白名单、紧急程度与覆盖边界见[事件推送](../engine/events.md)。
