# MCP 工具参考

stdio MCP 服务默认注册 17 个工具：13 个来自 `src/ra2yr_agent/actions/` 的 Action，4 个是进程与连接工具。Action 自带名字、描述、参数 schema、校验和实现，是工具的唯一来源；`EnginePort` 只被 Action 调用，本身不产生工具。通知接口 `notify_agent` 只供 Action 使用，不注册为模型工具，见 [EnginePort 通知模型](engineport.md#通知模型)。

Action 也可以只处理事件、不暴露为工具：它们声明关心哪些游戏事件，收到后自行决定是否调用 `notify_agent` 通知模型。这类 Action 不出现在 `tools/list`，也不能经 `tools/call` 调用，但同样受下面的配置开关约束——关掉它就等于不再产生相应的通知。可配置名为 `building_ready`、`unit_lost`、`player_defeated`、`match_lifecycle`；事件字段、紧急策略与覆盖边界见[通用事件推送](events.md)。

工具集合可由配置文件收窄，但只作用于 Action：默认读取 `config/actions.local.json`（可用 `RA2YR_ACTIONS_CONFIG` 指定别的路径），缺失时全部启用。文件形如 `{"default": true, "tools": {"order_units": false}}`；`default` 决定未列出的 Action，出现未知名时服务启动失败而不是静默忽略。被禁用的 Action 不出现在 `tools/list`，直接调用返回“已被配置禁用”。

四个进程与连接工具（`start_game`、`get_game_status`、`connect_game`、`stop_game`）不是 Action，始终注册，不受该配置影响；把它们的名字写进配置会按未知名报错。

接口语义与限制见 [EnginePort 游戏接口](engineport.md)与[游戏进程生命周期接口](game-process.md)，本文只描述每个工具的参数、返回与错误。

## 通用约定

- 传输为 JSON-RPC 2.0 over stdio。成功结果的 `content[0].text` 是压缩 JSON，`structuredContent` 是同一份值。
- 枚举以值/名称组合出现，例如 `{"value": 2, "name": "IN_GAME"}`、`{"value": 5, "name": "GUARD"}`；未知值给 `null`，不猜。
- 缺省参数按 schema 默认值处理。未知参数与缺少必填参数都直接报工具错误，不静默忽略。
- 失败统一为 `isError: true`，`content[0].text` 是一句可读原因；这不是任务执行结果，只说明这次调用本身没成功。
- 观测类工具的第 `frame` 字段是本次观测帧号。连续调用可能跨帧，不应把多次调用当作原子快照。
- 服务源码改动后需重启 MCP 子进程，客户端才能看到新的工具或描述。

## 观测工具

### `refresh_state`

探测当前帧；同一帧/同一玩家名单内复用上次完整刷新，`force` 强制重读。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `force` | boolean | `false` | 同一帧内强制重新读取 |

```json
{"stage": {"value": 2, "name": "IN_GAME"}, "frame": 1234, "refreshed": true}
```

`refreshed=false` 表示复用了同帧缓存；游戏状态本身仍会传输一次。

### `get_game_info`

读取对局阶段、帧号与公开玩家名单。

无参数。

```json
{"stage": {"value": 2, "name": "IN_GAME"}, "frame": 1218,
 "players": [{"house_id": 0, "name": "<human player>", "country_id": "Alliance",
              "alive": true, "defeated": false, "current_player": true,
              "start_position": null, "start_cell": null, "color": null, "team": null}],
 "unavailable_fields": ["players.start_position", "players.start_cell",
                        "players.color", "players.team"]}
```

`start_position`、`start_cell`、`color`、`team` 目前恒为 `null`，并在 `unavailable_fields` 中列出。

### `get_player_state`

只读取当前玩家自己的身份与经济。

无参数。

```json
{"stage": {"value": 2, "name": "IN_GAME"}, "frame": 1218,
 "player": {"house_id": 0, "name": "<human player>", "country_id": "Alliance",
            "money": 8700, "power": {"output": 200, "drain": 10}, "defeated": false}}
```

未进入对局时 `player` 为 `null`。

### `query_units`

按 ID、英文类型名、所属方与可见性查询单位；结果来自对象池，IP 地址等内部标识不外露。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `id` | integer \| null | `null` | 对象池 ID；`null` 表示全部 |
| `type_name` | string \| null | `null` | 英文类型名精确匹配 |
| `owner` | `"self"` \| integer \| null | `null` | `"self"` 为当前玩家；整数为 House ID |
| `visible` | boolean \| null | `true` | `null` 表示不按可见性过滤 |
| `fields` | string[] \| null | `null` | 字段子集；`["*"]` 表示全部 |

可选字段：`id`、`type_name`、`type_name_zh`、`owner_house_id`、`is_mine`、`health`、`position`、`mission`、`veterancy`、`visible`、`observed_frame`、`*`。省略 `fields` 时只返回 `id`、`type_name`、`type_name_zh`、`is_mine`、`health`、`position`；显式指定字段时一律附带 `id`、`visible`、`observed_frame`。

```json
{"frame": 16917, "current_player_house_id": 0, "returned": 1,
 "units": [{"type_name": "Grizzly Battle Tank", "type_name_zh": "灰熊坦克",
            "owner_house_id": 0, "is_mine": true,
            "health": {"current": 300, "maximum": 300},
            "position": {"x": 28288, "y": 15488, "z": 0, "cell_x": 110, "cell_y": 60},
            "mission": {"value": 5, "name": "GUARD"},
            "veterancy": {"value": 0, "name": "RECRUIT"},
            "id": 2, "visible": true, "observed_frame": 16917}]}
```

`visible=false` 的行是最后可见状态，可能已被摧毁，不能当作实时数据，也不能当作下令依据。

### `query_buildings`

与 `query_units` 参数、返回结构相同，字段改为建筑可用集合：去掉 `mission`、`veterancy`，增加 `garrison`。默认字段为 `id`、`type_name`、`type_name_zh`、`is_mine`、`health`、`position`、`garrison`。

```json
{"garrison": {"current": 2, "maximum": 5}}
```

`garrison` 的任一侧在引擎给出负值时给 `null`。

## 生产与建造

### `list_buildable`

询问引擎当前玩家此刻能造哪些类型。判定来自游戏自身的 `CanBuild`，不是客户端按前置条件推算。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `include_unavailable` | boolean | `false` | 同时返回“已解锁但当前不可造”的类型 |
| `kind` | enum \| null | `null` | `building`、`unit`、`infantry`、`aircraft` |
| `line` | enum \| null | `null` | `structures`、`defense`、`infantry`、`vehicles`、`naval`、`aircraft` |

```json
{"house_unique_id": 1012345, "buildable": 2, "returned": 2,
 "items": [{"type_id": "GAPOWR", "type_name": "Allied Power Plant",
            "kind": "building", "line": "structures", "cost": 800,
            "tech_level": 1, "available": true}]}
```

`buildable` 是引擎给出的可建总数，`returned` 是过滤后的条数。排序为侧边栏产线顺序，同产线内按造价与标识符。

### `get_production_state`

报告当前玩家六条产线的状态，按侧边栏顺序排列。

无参数。

```json
{"frame": 2742, "lines": [
  {"line": "structures", "has_factory": true,
   "current": {"type_id": "GAPOWR", "type_name": "Allied Power Plant",
               "progress": 54, "total": 54},
   "queue": [], "ready_to_place": true, "on_hold": false, "paused": false},
  {"line": "defense", "has_factory": false, "current": null, "queue": [],
   "ready_to_place": false, "on_hold": false, "paused": false}]}
```

- `has_factory`：该产线此刻是否有活动工厂。工厂按需创建、空闲后被引擎移除，所以空闲线 `current` 为 `null`。
- `queue`：保留引擎顺序，连续相同类型合并为 `count`。
- `progress` / `total`：`progress` 从 0 递增到 `total`（54）即完成。
- `ready_to_place`：建筑已完工、等待 `place_building`。
- `on_hold`：引擎因资金不足自动暂停。
- `paused`：玩家通过 `control_production` 暂停了尚未完工的在产物品。

### `produce`

为该类型下生产单；返回时只表示引擎已接受订单，不代表造完。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 必填 | INI 标识（如 `GAPOWR`）或英文显示名，不区分大小写 |
| `count` | integer | `1` | 1–64 |

```json
{"line": "infantry", "type_id": "E1", "type_name": "GI",
 "requested": 3, "confirmed": 3, "cost_each": 200}
```

`confirmed` 是引擎实际接受的条数，资金不足时可能小于 `requested`。同一条产线内单位排队；建筑一次只能造一个，`count` 必须为 1，且产线已有在产物时会拒绝而不是替换。

### `place_building`

放置已完工的建筑。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `type` | string | 必填 | 待放置建筑的类型标识或名称 |
| `x` | integer \| null | `null` | 地图格 X；与 `y` 同时给出 |
| `y` | integer \| null | `null` | 地图格 Y |

```json
{"type_id": "GAPOWR", "type_name": "Allied Power Plant",
 "cell": {"x": 31, "y": 79}, "position": {"x": 8064, "y": 20352}, "placed": true}
```

省略坐标时以己方建筑中心为锚点向外搜索，由引擎判定合法格并取最近的一个。`placed` 表示引擎是否已把完工对象从工厂释放；超时未释放返回 `false`。

### `control_production`

修改一条产线的状态。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `action` | enum | 必填 | `suspend`、`resume`、`cancel_current`、`remove_queued` |
| `line` | enum | 必填 | 六条产线之一 |
| `type` | string \| null | `null` | 仅 `remove_queued` 需要 |
| `count` | integer | `1` | 仅 `remove_queued` 使用，1–64 |

返回该产线的最新状态，并附带 `changed`：

```json
{"line": "infantry", "has_factory": true,
 "current": {"type_id": "E1", "type_name": "GI", "progress": 29, "total": 54},
 "queue": [], "ready_to_place": false, "on_hold": false, "paused": true,
 "changed": true}
```

`cancel_current` 要求该产线确实在产，取消后队列中的下一件继续；`remove_queued` 只作用于队列，已在生产的那一件要用 `cancel_current`，队列里没有该类型时 `changed` 为 `false`。

## 单位命令

三组工具按目标形状划分。`unit_ids` 必须非空、无重复，来自 `query_units` 的 `id`；源必须是当前观测到、存活、在地图上且属于本机玩家的单位。

### `order_units_to_cell`

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `unit_ids` | integer[] | 必填，至少一项 |
| `action` | `move` \| `attack_move` | 必填 |
| `x`、`y` | integer | 必填，地图格索引，不是引擎坐标 |

### `order_units_to_target`

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `unit_ids` | integer[] | 必填，至少一项 |
| `action` | `attack` \| `capture` \| `repair` | 必填 |
| `target_id` | integer | 必填，当前观测到的单位或建筑 ID |

`capture` 与 `repair` 保留不同意图，但都走工程师进入建筑的捕获任务，实际维修或占领由引擎按目标决定。

### `order_units`

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `unit_ids` | integer[] | 必填，至少一项 |
| `action` | `stop` \| `deploy` | 必填 |

`deploy` 执行单位自身的部署动作，效果取决于单位类型。

三个工具返回同一形状：

```json
{"action": "move", "unit_ids": [2, 3], "submitted": true}
```

`submitted=true` 只在游戏循环完成下令处理、返回匹配 command id 的类型化回执后给出；本地写入或排队确认都不算。它不保证引擎接受该动作，也不代表到达、命中或部署成功。命令是 fire-and-forget：不跟踪任务、不设失败条件、不自动重试；后续状态请自行查询。

## 进程与连接工具

这四个工具只管理游戏进程和本服务的连接，不改变对局内容。

### `start_game`

启动已准备的游戏副本，或报告已在运行的实例。无参数。

```json
{"state": "running", "game": {"game_id": "game-75449deb9bc04e6e", "pid": 36424,
 "state": "running", "engine_ready": true, "port": 14521,
 "directory": "/mnt/d/Games/ra2yr-agent"}}
```

### `get_game_status`

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `game_id` | string \| null | `null` | 指定后校验是否与该实例匹配 |

```json
{"state": "running", "game": {"game_id": "game-75449deb9bc04e6e", "pid": 36424,
 "state": "running", "engine_ready": true, "port": 14521,
 "directory": "/mnt/d/Games/ra2yr-agent"},
 "directory": "/mnt/d/Games/ra2yr-agent", "port": 14521}
```

无实例时 `game` 为 `null`。`engine_ready` 只表示端口在监听，不代表已进入对局。

### `connect_game`

把命令通道重新绑定到当前运行的游戏实例。游戏重启、或报错提示连接已过期后调用；重复调用是安全的。

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `game_id` | string \| null | `null` | 指定后校验是否与该实例匹配 |

```json
{"state": "running", "game": {"game_id": "game-75449deb9bc04e6e", "pid": 36424,
 "state": "running", "engine_ready": true, "port": 14521,
 "directory": "/mnt/d/Games/ra2yr-agent"},
 "directory": "/mnt/d/Games/ra2yr-agent", "port": 14521,
 "connection": {"instance_id": "18e15f39d6da28e8-1-…", "previous_instance_id": null,
                "restarted": false, "attached": true}}
```

`restarted=true` 表示服务实例标识变化，此前的观测缓存已失效，需要重新查询。没有运行中的游戏时报错并提示先用 `start_game`。普通工具调用也会在需要时自动建连，因此这个工具不是每次必调。

### `stop_game`

| 参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `game_id` | string | 必填 | 目标实例 |
| `force` | boolean | `false` | 直接终止进程，而不是请求窗口关闭 |

```json
{"game_id": "game-75449deb9bc04e6e", "state": "stopped", "stopped": true, "forced": false}
```

## 错误语义

| 情况 | 表现 |
| --- | --- |
| 未知工具、未知参数、缺少必填参数 | `isError: true`，可读原因 |
| 参数类型或范围不合法 | `isError: true`，可读原因 |
| 未进入对局 | `isError: true`，例如需要先开始一局 |
| 游戏连接失败或引擎拒绝 | `isError: true`，透出引擎或连接原因 |
| 下令回执缺失或超时 | `isError: true`，说明提交结果未知，不应自动重试 |
| 连接已退役 | `isError: true`，提示调用 `connect_game` |

工具错误不会伪装成空对局或任务执行结果。
