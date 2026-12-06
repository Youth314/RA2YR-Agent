# UI 调用消息字段

本文件定义 UI 调用层（`UiCall`）的字段清单。目标是让调用形态可复用、可验证、可重放；字段只描述 UI 输入和决策上下文，不包含 `Action`/`Mission`/`Event`。

## 原则

- 一个字段必须对应游戏里真实读取的状态，或重放必需的前置状态；
- 能力是字段组合，不是新的消息类型；
- 指针不进协议，只传 `UniqueID` 和快照；
- 引擎内部结果不作为输入。

## 信封

| 字段 | 用途 | 原因 | 目标 |
| --- | --- | --- | --- |
| `frame` | 记录/重放时的游戏帧 | L2 依赖当前游戏状态 | 拒绝过期重放、给日志排序 |
| `capture_seq` | 捕获端单调序号，不是游戏字段 | 一次操作可能拆成多条记录；便于排序和排查 | 归组、排序；不用于游戏侧同帧合并/去重 |
| `origin` | `human` / `synthetic` / `capture` | 区分真人操作与注入 | 过滤录制数据、审计 |
| `player_house` | 当前玩家 House 索引 | L2 读 `CurrentPlayer`，目标解析依赖玩家 | 在正确席位重放 |
| `form` | 调用形态 | 游戏有多个 UI 入口 | 一个 `oneof` 分派 |

## 通用上下文

| 字段 | 用途 | 原因 | 目标 |
| --- | --- | --- | --- |
| `selection` | 当前选中对象 ID 列表 | L2 不直接读，但 L3 用选中集下单 | 复现多单位命令 |
| `modes.building_type` | 当前放置建筑类型 | L2 在 `CurrentBuildingType` 非零时返回 0 | 识别放置状态 |
| `modes.repair` | 维修模式 | L2 的 `RepairMode` 分支 | 重放维修点击 |
| `modes.sell` | 出售模式 | L2 的 `SellMode` 分支 | 重放出售点击 |
| `modes.power` | 电力开关模式 | L2 的 `PowerToggleMode` 分支 | 重放电力切换 |
| `modes.planning` | 规划模式 | L2 的 `PlanningMode` 分支 | 重放路径点/规划 |
| `modes.beacon` | 信标模式 | L2 的 `PlaceBeaconMode` 分支 | 重放信标放置 |
| `modes.super_index` | 当前超武槽 | L2 在 `CurrentSWTypeIndex != -1` 时调用超武类型 vtable | 重放超武发射 |
| `modes.unknown_11bc` | 未知模式字段 | L2 非零时返回 `DragWaypoint` | 待能力组确认 |
| `keys.ctrl` | Ctrl 状态 | L2 未直接读取；选择/伪装/守卫等入口可能使用 | 复现组合语义（待确认入口） |
| `keys.alt` | Alt 状态 | L2 未直接读取；强制移动/集结点等入口可能使用 | 复现组合语义（待确认入口） |
| `keys.shift` | Shift 状态 | L2 未直接读取；增删选/攻击移动/排队等入口可能使用 | 复现组合语义（待确认入口） |
| `keys.force_fire` | 强制攻击键（`KeyForceFire1/2`） | L2 **未**直接读取；由其他入口处理 | 复现强制攻击（待定位） |
| `keys.force_move` | 强制移动键（`KeyForceMove1/2`） | L2 **未**直接读取；由其他入口处理 | 复现强制移动（待定位） |
| `keys.force_select` | 强制选择键（`KeyForceSelect1/2`） | L2 直接通过 `InputManagerClass` 读取 | 复现该键语义（行为待确认） |
| `target.cell` | 点击格 | L2 参数；地面/区域/放置/路径点都用 | 重放地面目标 |
| `target.object` | 点击对象引用 | L2 参数；对象目标用 | 重放对象目标 |

## `UiObjectRef`

| 字段 | 用途 | 原因 | 目标 |
| --- | --- | --- | --- |
| `valid` | 引用是否有效 | 原始指针可能失效 | 避免解引用崩溃 |
| `error` | `null` / `not_found` / `dead` / `limbo` / `no_type` | 错误要可诊断 | 重放前明确拒绝 |
| `unique_id` | 对象稳定 ID | 指针不能跨帧 | 按 ID 重新解析 |
| `type_id` | 类型 ID（如 `GACNST`） | 能力差异由类型决定 | 映射表按类型区分 |
| `category` | building/infantry/unit/aircraft | 分支多用类别 | 快速筛选 |
| `owner_house` | 所属 House | 敌我/盟友判断 | 重放同一关系 |
| `cell` | 对象位置 | 目标/射程/进入判断 | 验证目标 |
| `health` | 当前血量 | 部分能力依赖状态 | 快照，不作长期真值 |
| `max_health` | 最大血量 | 归一化/显示 | 验证 |
| `is_selected` | 是否选中 | 选择状态 | 验证 |
| `in_limbo` | 是否离场 | 避免对已消失对象操作 | 错误处理 |
| `is_dead` | 是否死亡 | 同上 | 错误处理 |


## 对象 ID 生命周期

Python 侧 `object_id` 是观察池快照的句柄，不是跨帧稳定的游戏指针。对象死亡、离场或池重排后，同一 `object_id` 可能过期或指向新对象；调用前必须 `refresh_state(force=True)` 并重新 `query_units`/`query_buildings`，不要跨帧缓存 ID。`resolve_address` 对未知/过期 ID 抛 `QueryValidationError`，调用方应重新查询，而不是重试旧 ID。

## 键状态来源

| 状态 | 游戏来源 | 是否 L2 直接读取 |
| --- | --- | --- |
| Ctrl/Alt/Shift | 输入处理 `0x54F200` 把 VK 0x10/0x11/0x12 编码成 `WWKey` 位 `0x100/0x200/0x400` | 否 |
| `force_select` | `KeyForceSelect1/2`（`0xA8EC08/0xA8EC0C`） | 是 |
| `force_fire` | `KeyForceFire1/2`（`0xA8EC00/0xA8EC04`） | 否 |
| `force_move` | `KeyForceMove1/2`（`0xA8EBF8/0xA8EBFC`） | 否 |

`0x4E17xx` 会把三种 force 键聚合成位掩码：`0x1=select`、`0x2=fire`、`0x4=move`。`CommandClass::Execute` 的按名派发已定位在 `0x533F50`，当前调用传 `WWKey=0`；带修饰键的路径待确认。

## 形态字段

### Select

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `source` | `click`/`drag`/`type`/`group`/`filter`/`step`/`cancel` | F1 有多种选择方式 |
| `objects` | 目标对象 | 点击/框选结果 |
| `group` | 编队号 | 1–9 编队 |
| `type_id` | 类型选择 | T 键 |
| `filter` | `attackable`/`veterancy`/`health` | P/Y/U |
| `drag_rect` | 框选矩形 | 框选 |

### Click

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `target` | cell 或对象 | F2/F3/F4 的点击目标 |
| `mods` | Ctrl/Alt/Shift | 强制/守卫/攻击移动 |
| `modes` | 当前模式 | 维修/出售/规划/信标 |
| `selection` | 选中集 | L3 执行 |

### Command

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `command` | 命令 ID/名 | S/X/D/G/K/L |
| `selection` | 选中集 | 命令作用于选中单位 |
| `modes` | 当前模式 | 部分命令依赖 |

### Place

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `building_type` | 建筑类型 | 放置目标 |
| `cell` | 目标格 | 占地中心 |
| `foundation` | 占地格 | 合法性校验 |
| `mods` | 修饰键 | 集结点/防误选 |

### Superweapon

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `index` | 超武槽 | 0–11 |
| `stage` | `select`/`launch`/`source`/`target` | 两段式超武 |
| `target` | cell/对象 | 发射目标 |
| `selection` | 源单位 | 超时空 |

### Sidebar

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `tab` | 页签 | 建筑/防御/步兵/车辆 |
| `item` | 项目类型 | 可建造项 |
| `action` | produce/suspend/resume/cancel/remove/queue | 侧栏操作 |
| `count` | 数量 | 排队 |
| `queue` | 是否排队 | 生产队列 |

### Camera

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `region` | minimap/tactical | 输入区域 |
| `cell`/`pixel` | 目标位置 | 镜头/雷达 |
| `action` | move/follow/home/bookmark | 镜头操作 |

### Waypoint

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `mode` | move/attack_move/force_attack/patrol/delete | 路径点类型 |
| `points` | 路径点列表 | 多步流程 |
| `tasks` | 每点任务 | 混合路径 |

### Social

| 字段 | 用途 | 原因 |
| --- | --- | --- |
| `house` | 目标 House | 结盟/外交 |
| `channel` | all/allies/players | 聊天 |
| `message` | 文本 | 聊天 |
| `beacon_text` | 信标文字 | 信标 |

## 明确不进入

- `action`、`mission`、`event`；
- `ClickMission`/`ClickEvent` 参数；
- `caller`、引擎内部地址；
- 引擎解析出的语义标签（间谍伪装等按实际效果映射）。

## 当前状态

| 组 | 状态 |
| --- | --- |
| `frame`、`player_house`、`modes`、`keys`、`target` | L2 直接读取，已定位 |
| `selection` | L3 必需，L2 不直接读 |
| `UiObjectRef` | 字段已定，需实机验证类型/错误路径 |
| `Select`/`Command` | 需要定位选择/命令入口 |
| `Place`/`Superweapon`/`Waypoint` | 部分走 L2/L3，部分待定位 |
| `Sidebar`/`Camera`/`Social` | 入口待定位 |
