# UI Context 字段

本文件定义“纯 UI Context”的字段集合：输入、持久状态、目标和 UI 决策动作。引擎内部的 `mission`/`event` 不属于 UI Context，只作为验证结果，见[捕获字段说明](capture-fields.md)。

## 信封

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `frame` | int | 游戏帧号，用于过期检查 |
| `seq` | int | 捕获序号 |
| `origin` | enum | `human` / `synthetic` / `capture` |
| `player_house` | int | 本地玩家 House 索引 |
| `region` | enum | `tactical` / `sidebar` / `minimap` / `dialog` / `menu` |
| `phase` | enum | 游戏阶段（可选） |

## 输入

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `device` | enum | `mouse` / `keyboard` |
| `button` | enum | `left` / `right` / `middle` |
| `key` | int/string | 虚拟键或命令绑定 |
| `mods.ctrl` | bool | Ctrl |
| `mods.alt` | bool | Alt |
| `mods.shift` | bool | Shift |
| `double_click` | bool | 双击 |
| `repeat` | bool | 按住重复 |
| `force_fire` | bool | 强制攻击键状态 |
| `force_move` | bool | 强制移动键状态 |
| `force_select` | bool | 强制选择键状态 |
| `cursor_cell` | {x,y} | 光标所在格 |
| `cursor_object` | id | 光标下对象（可空） |
| `cursor_screen` | {x,y} | 像素坐标，侧栏/小地图用 |
| `raw_target` | cell/object | 原始点击目标，未经引擎调整 |

## 选择

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `objects` | id[] | 选中对象 ID 列表 |
| `count` | int | 数量 |
| `active` | id | 主对象 |
| `source` | enum | `click` / `drag` / `type` / `team` / `hotkey` / `programmatic` |
| `group` | int | 编队号 1–9 |
| `type_id` | string | 类型选择的目标类型 |
| `filter` | enum | `attackable` / `veterancy` / `health` / `type` |
| `drag_rect` | {x1,y1,x2,y2} | 框选矩形 |

## 目标

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `kind` | enum | `cell` / `object` / `none` |
| `cell` | {x,y} | 目标格 |
| `object_id` | id | 目标对象 |
| `object_type` | string | 类型 ID，如 `GACNST` |
| `owner_house` | int | 目标所属 House |
| `house` | int | 外交/结盟目标 House |
| `valid` | bool | 当前光标动作是否可执行 |

## 动作/命令

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `action` | enum | 鼠标 Action：Move、Attack、GuardArea、AttackMoveNav 等 |
| `command` | enum/string | 键盘命令：Stop、Scatter、Deploy、Guard、Repair、Sell 等 |
| `stage` | enum | 超武/放置等阶段：select、launch、source、destination |
| `super_index` | int | 当前超武槽 0–11 |
| `building_type` | string | 放置/集结点/主工厂对应的建筑类型 |
| `tab` | enum | 生产页签：structures/defense/infantry/vehicles/naval/aircraft |
| `item` | string | 侧栏项类型 ID |
| `line` | enum | 生产线路 |
| `count` | int | 生产数量或队列数 |
| `queue` | bool | 是否排队 |
| `waypoints` | cell[] | 路径点 |
| `waypoint_tasks` | enum[] | 每个路径点的任务：move/attack/guard/patrol |
| `waypoint_mode` | bool | 是否处于路径模式 |
| `planning` | bool | Planning Mode |

## 持久 UI 状态

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `mode.sell` | bool | 出售模式 |
| `mode.repair` | bool | 维修模式 |
| `mode.power` | bool | 电力开关模式（YR 未发现） |
| `mode.planning` | bool | 规划模式 |
| `mode.beacon` | bool | 信标模式 |
| `placing_type` | string | 手上建筑类型 |
| `placing_foundation` | cell[] | 建筑占地格 |
| `current_super_index` | int | 当前选中的超武 |
| `current_tab` | enum | 当前生产页签 |
| `dragging_rectangle` | bool | 框选中 |
| `follow_object` | id | 跟随对象 |
| `camera_center` | {x,y} | 镜头中心（视角动作需要） |
| `camera_zoom` | int | 缩放（如适用） |

## 各族扩展

### 选择/编队

- `objects`、`active`、`source`、`group`、`type_id`、`filter`、`drag_rect`。

### 侧栏生产

- `tab`、`item`、`line`、`action`（produce/suspend/resume/cancel/remove/primary）、`count`、`queue`。

### 放置/集结点/主工厂

- `building_type`、`placing_foundation`、`cell`、`valid`；
- `rally_building_id`、`rally_cell`；
- `primary_building_id`。

### 超武

- `super_index`、`stage`、`selection`（超时空源单位）、`source_cell`、`target`。

### 小地图/视角

- `region=minimap`、`cursor_cell`、`cursor_screen`、`button`；
- `camera_center`、`follow_object`、`bookmark`。

### 路径点/规划

- `waypoint_mode`、`waypoints`、`waypoint_tasks`、`planning`。

### 会话/社交

- `house`（结盟目标）、`channel`（all/allies/players）、`message`、`beacon_text`、`taunt_id`、`cheer`。

## 明确不属于 UI Context

- `mission`、`event`、`target`/`cell`/`nearest` 的引擎调用参数；
- `caller`、`target_id`、`target_rtti` 等从引擎结果派生的字段；
- 引擎内部的寻路、射程、伤害、生产逻辑。

## 当前捕获覆盖

| 组 | 状态 |
| --- | --- |
| `frame`、`seq`、`mods`、`selection` | 已有（selection 用 UniqueID） |
| `action`、`object` | 已有（仅 cell 分派路径） |
| `command`、`tab`、`item`、`mode`、`super_index`、`waypoints` | 缺 |
| `input.button`、`key`、`region`、`cursor_*`、`raw_target` | 缺 |
| `target.kind/object_type/owner` | 部分（`target_id` 有，类型缺） |

## 执行层使用

执行层只使用本文件的字段；`engine_result` 字段只用于验证。具体入口见[边界记录](boundaries.md)。
