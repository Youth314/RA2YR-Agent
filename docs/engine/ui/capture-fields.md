# UiCapture 字段说明

本文件解释 `ui-capture.jsonl` 每条记录的字段含义、来源和当前可靠性。纯 UI Context 的完整字段集合见[UI Context 字段](ui-context.md)。执行边界见[执行约定](conventions.md)。

## 字段层次

| 层 | 字段 | 用途 |
| --- | --- | --- |
| `input` | 尚未捕获：鼠标键、屏幕区域、原始点击目标 | 执行层输入 |
| `state` | `mods`、`selection`、`frame` | 上下文快照 |
| `ui_action` | `action`、`object`、`aux` | `DecideAction` 之后的 UI 决策 |
| `engine_result` | `mission`、`event`、`target`、`cell`、`nearest`、`caller` | 引擎处理后的调用，仅用于验证 |
| `derived` | `target_id`、`target_rtti`、`cell_x/y`、`nearest_x/y` | 从引擎结果解码 |
| `meta` | `t`、`kind` | 采集元数据 |

执行层只使用 `input`、`state` 和 `ui_action`；`engine_result` 不作为输入，也不能拿来构造请求。

## 三类记录

一次点击可能产生多条记录：

1. `action`：UI 分派点（`0x4D7DCC`）记录的 Action 决策。
2. `mission`：引擎内部 `ClickMission` 的结果，每个被下令的单位一条。
3. `event`：引擎内部 `ClickEvent` 的结果，用于停止、散开、部署等命令。

顺序通常是 `action` → `mission`/`event`；对象目标的部分动作可能只有 `mission`，没有 `action`。

## 公共字段

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `t` | 记录时间，`GetTickCount` 毫秒（系统启动后） | 捕获时读取 |
| `frame` | 游戏帧号 | `Unsorted::CurrentFrame` |
| `kind` | `action` / `mission` / `event` | 记录类型 |

## ACTION

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `source` | 固定为 `dispatch`，表示来自 Action 分派点 | 捕获代码 |
| `action` | Action 数值；1=Move、5=Attack、26=GuardArea、62=AttackMoveNav | `EBP` |
| `object` | 被下令的对象指针 | `ESI` |
| `aux` | 分派点的辅助寄存器值；含义未解码，暂视为不透明 | `EDI` |
| `mods` | 记录时 Ctrl/Alt/Shift 是否按下 | `GetAsyncKeyState` |
| `selection` | 当前选中对象的 UniqueID 列表 | `TechnoClass::Array` + `IsSelected` |

## MISSION

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `mission` | Mission 数值；1=Attack、2=Move、11=Area_Guard、16=Unload | `ClickMission` 第 1 个栈参数 |
| `object` | 被下令的对象指针 | `ECX` |
| `target` | 目标对象槽；可能是对象指针，也可能是地面目标指针 | 第 2 个栈参数 |
| `cell` | 目标格槽；移动时为 `CellClass*`，其他动作通常为 0 | 第 3 个栈参数 |
| `nearest` | 最近目标格槽；移动时通常与 `cell` 相同 | 第 4 个栈参数 |
| `caller` | 游戏内部调用点地址，用于定位代码路径 | 返回地址 |
| `source` | 当前推断：`cell` / `object` / `unknown` / `none` | 捕获代码 |
| `target_id` | 目标对象在 `TechnoClass::Array` 中时，其 UniqueID；否则 0 | 捕获代码 |
| `target_rtti` | 目标对象 RTTI；当前受 YRpp 桩影响，常为 0，暂不可信 | `WhatAmI()` |
| `cell_x` / `cell_y` | 目标格坐标；当前对部分路径为 -1 | `CellClass::MapCoords` |
| `nearest_x` / `nearest_y` | 最近格坐标；当前常为 -1 | `CellClass::MapCoords` |
| `mods` | 记录时修饰键状态 | `GetAsyncKeyState` |
| `selection` | 选中集快照 | `TechnoClass::Array` |

## EVENT

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `event` | 事件数值；6=IDLE、7=SCATTER、9=DEPLOY | `ClickEvent` 栈参数 |
| `object` | 被下令的对象指针 | `ECX` |
| `caller` | 内部调用点 | 返回地址 |
| `mods` | 修饰键状态 | `GetAsyncKeyState` |
| `selection` | 选中集快照 | `TechnoClass::Array` |

## 如何读一行

- 先看 `kind`：`action` 是点击决策，`mission` 是下单结果，`event` 是命令事件。
- `mods` 用来区分同一 Action 下的强制/普通：`alt` = 强制移动，`ctrl` = 强制攻击，`ctrl+shift` = 攻击移动尝试。
- `source=cell` + `cell_x/y`：地面目标；`source=object` + `target_id`：对象目标；`source=unknown`：非对象目标但还没解码。
- 多单位操作会有多条 `mission`，用 `frame` 和 `selection` 归组。

## 当前限制

- `cell_x/y` 对移动路径目前可能是 -1：范围校验过严，下一版改为对 `cell`/`nearest` 直接按 `CellClass*` 读取。
- `target_rtti` 不可信：YRpp 的 `WhatAmI()` 是返回 0 的桩；下一版改用类型 ID（如 `GACNST`）。
- `aux` 未解码。
- 对象目标的部分动作没有 `action` 记录。
- 攻击移动仍显示 `action=1`，按键组合待确认。
