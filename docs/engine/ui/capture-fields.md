# UiCapture 字段说明

本文件解释 `ui-capture.jsonl` 中 `kind:"click"` 记录的字段。捕获点是 `0x4AE750`，记录的是点击分发前的 L2 上下文，不记录 Action、Mission 或 Event。执行边界见[执行约定](conventions.md)。

## 公共字段

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `t` | 记录时间，`GetTickCount` 毫秒 | 捕获时读取 |
| `frame` | 游戏帧号 | `Unsorted::CurrentFrame` |
| `kind` | 固定为 `click` | 捕获代码 |
| `seq` | 本次进程内的点击序号 | 捕获代码 |
| `caller` | `0x4AE750` 的返回地址，用于确认路径 | 栈 |
| `player` | 当前玩家 House 的 `ArrayIndex` | `HouseClass::CurrentPlayer` |

## 点击目标

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `cell.x` / `cell.y` | 点击的地图格 | `0x4AE750` 的 `CellStruct` 参数 |
| `target` | 目标对象；地面点击为 `null` | `0x4AE750` 的第一个参数 |
| `target.ptr` | 对象指针 | 参数 |
| `target.valid` | 指针在 `TechnoClass::Array` 中且未 limbo、UniqueID 非 0 | 捕获代码 |
| `target.unique_id` | 对象 UniqueID | `TechnoClass` 字段 |
| `target.health` / `target.in_limbo` | 当前生命值与 limbo 状态 | `TechnoClass` 字段 |

对象目标只记录对象身份，不记录它的显示类型或伪装类型；重放时由游戏重新解析。

## 决策上下文

| 字段 | 含义 | 来源 |
| --- | --- | --- |
| `selection` | 当前选中对象的 UniqueID 列表 | `TechnoClass::Array` + `IsSelected` |
| `modes.repair/sell/power/planning/beacon` | 当前 UI 模式 | `DisplayClass` 字段 |
| `modes.super_index` | 当前超武槽 | `DisplayClass+0x11B8` |
| `modes.unknown_11bc` | 尚未命名的相邻字段，仅原样记录 | `DisplayClass+0x11BC` |
| `keys.ctrl/alt/shift` | 物理修饰键状态 | `GetAsyncKeyState` |
| `keys.force_fire/force_move/force_select` | 游戏强制键状态 | `IsKeyPressed` |

## 不记录的字段

- `Action`：由每个选中对象的 `+0x70`/`+0x74` 在 `0x4AE750` 内重新计算；
- `Mission` / `Event`：属于引擎内部结果，不作为重放输入；
- 屏幕坐标：当前从 cell/object 直接重放，不需要屏幕点。

## 当前限制

- 对象目标的字段还未在真实对象点击上验证；
- `target` 记录指针与 UniqueID，未记录类型 ID；
- 尚未记录 `mark` 分段或屏幕点；
- 联机同步未验证。
