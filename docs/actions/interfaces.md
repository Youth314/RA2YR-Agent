# Action 可调用的接口

Action 通过宿主传入的 `EnginePort` 实例调用游戏，所有方法使用关键字参数，返回可 JSON 序列化的字典。本文只描述调用面；返回形态、枚举写法和错误类型见 [约定](conventions.md)。

## 观测

### `refresh_state(*, force=False)`

探测当前帧并按需刷新共享观测。正常查询会自行调用，Action 只在需要显式重试时使用。返回 `{"stage", "frame", "refreshed"}`；`refreshed=false` 表示复用了本帧已完成的刷新，不是失败。

### `get_game_info()`

返回对局阶段、帧号和公开玩家名单。玩家项含 `house_id`、`name`、`country_id`、`alive`、`defeated`、`current_player`、`superweapons`；出生位置、颜色、队伍当前恒为 `null` 并列入 `unavailable_fields`。名单包含中立与特殊 House，不能据此统计参赛人数。

`superweapons` 是每个玩家持有的超级武器与支援技能列表，每项只含 `type`（0–11）和 `id`。引擎在 `SuperWeaponType` 里把「超级武器」和「支援技能」当作同一类东西，伞兵、侦察机、电力护盾都在其中，发射入口也是同一个。

**只暴露类型，不暴露充能状态**：每次快照替换各玩家的超武列表，只投影当前已授予的类型，不保留历史条目。就绪通知来自 `superweapon_ready` 事件，实际能否发射由引擎在执行命令时判定。

### `get_player_state()`

只返回本机玩家的身份与经济：`house_id`、`name`、`country_id`、`money`、`power.output`、`power.drain`、`defeated`。未进入对局时 `player` 为 `null`，不是错误。

### `query_units(...)` 与 `query_buildings(...)`

两者参数相同，条件取交集：`id`、`type_name`（精确英文名）、`owner`（`"self"` 或 House 编号）、`visible`、`fields`。默认返回精简字段集，`fields=["*"]` 返回全部；显式列字段时会自动补 `id`、`visible`、`observed_frame`。

- `id` 是本实例分配的不透明观测 ID，单位与建筑共用同一编号空间。
- `visible=false` 的行是最后可见状态，可能已被摧毁，不能当作实时数据。
- 建筑多 `garrison` 字段，单位多 `mission`、`veterancy`；投影不适用的字段会报错。
- 建筑另可点名 `being_repaired`，表示引擎当前的维修状态；它不在默认字段集里，需要 `fields=["being_repaired"]` 或 `fields=["*"]` 才会返回。它表示「正在修」，不是玩家把开关拨到了开：建筑满血后引擎会自行清除这个标记。
- 建筑还可点名 `is_primary_factory`，表示这栋建筑当前是否是所在产线的主工厂；同样不在默认字段集里。
- 单位可点名 `passengers`（`current` 载员数与 `maximum` 容量）和 `inside_transport`。载具用它判断还能不能装人；`inside_transport` 说明这个单位自己正待在别的载具里。**已经上车的单位会离开战场投影**，所以查不到它的行，只能从载具的 `passengers.current` 看出装了几个人。
- 没有分页或数量上限参数，不静默截断。

## 生产

### `list_buildable(*, include_unavailable=False, kind=None, line=None)`

询问引擎当前可建造的类型，判定来自游戏自身 `CanBuild`。每项含 `type_id`、`type_name`、`kind`、`line`、`cost`、`tech_level`、`available`。`include_unavailable=true` 会带上已解锁但暂时不可造的类型。

产线取值：`structures`、`defense`、`infantry`、`vehicles`、`naval`、`aircraft`。不同产线并行推进，同一条产线内串行排队；`kind` 是显示分类，不能用来判断并行性。

### `get_production_state()`

返回本机六条产线，按侧边栏顺序：`line`、`has_factory`、`current`、`queue`、`ready_to_place`、`on_hold`、`paused`。`current` 含 `type_id`、`type_name`、`progress`、`total`；`ready_to_place` 表示建筑已完工等待 `place_building`；`on_hold` 是引擎因资金不足自动暂停；`paused` 只表示玩家主动暂停了在产物品。

### `produce(*, type, count=1)`

提交生产请求，返回 `line`、`type_id`、`type_name`、`requested`、`confirmed`、`cost_each`。`confirmed` 是引擎实际接受的条数，资金不足时可能小于 `requested`。建筑一次只能造一个，`count` 必须为 1，产线已有在产物时再下单会被拒绝。`count` 上限 64。

### `place_building(*, type, x=None, y=None)`

放置已完工的建筑，返回 `type_id`、`type_name`、`cell`、`position`、`placed`。省略坐标时以本机建筑中心为锚点向外搜索，由引擎判定合法格；给出 `x`、`y` 时按地图格索引放置，该格不合法则报错。

### `control_production(*, action, line, type=None, count=1)`

单条产线控制：`suspend`、`resume`、`cancel_current`、`remove_queued`。`cancel_current` 要求该产线确实在产，不需要 `type`；`remove_queued` 必须给出 `type`，只作用于队列。返回该产线最新状态并附带 `changed`。

## 单位命令

三组接口按目标形状划分，返回同一形状的回执：

| 方法 | `action` | 目标 |
| --- | --- | --- |
| `order_units_to_cell(*, unit_ids, action, x, y)` | `move`、`attack_move` | 地图格索引 |
| `order_units_to_target(*, unit_ids, action, target_id)` | `attack`、`capture`、`repair` | 观测到的单位或建筑 ID |
| `order_units(*, unit_ids, action)` | `stop`、`deploy`、`unload`、`guard`、`scatter` | 无 |

- `unit_ids` 来自 `query_units`，必须非空、无重复；源必须当前可见、存活、在地图上，且属于本机玩家。
- 命令下发前会强制刷新并重新核对身份；所有 ID 都解析成功后才发送。
- `submitted=true` 只表示游戏循环完成下令处理，不表示到达、命中和任务成功。
- 命令是 fire-and-forget：不等待结果、不自动重试。提交结果未知时不要整批重发。
- `capture` 与 `repair` 都走工程师进入建筑的原生任务，实际效果由引擎判定。驻军一座民房同样属于 `capture`：把目标变为我方与驻军是同一个原生任务，目标类型不同，结果不同。
- 把步兵装上运输载具目前**没有可用命令**；从载具卸下用 `unload`。
- `unload` 让运输载具卸下载员，发起方是载具本身；`guard` 是警戒，`scatter` 是散开，三者都不需要目标。
- 引擎拒绝一次下令时会返回失败，命令因此报错而不是伪装成已受理。

## 建筑命令

### `sell_buildings(*, building_ids)`

出售本机当前观测到的建筑，返回 `action`、`building_ids`、`submitted`。`building_ids` 来自 `query_buildings`，形状、可见性、在地图上与本机归属的校验同单位命令；引擎决定每座建筑能否出售，哪些建筑可卖是静态规则，不在字段中表达。扣款、退款和建筑消失都在回执之后发生，需要另行观测确认。

### `set_building_repair(*, building_ids, on)`

设置本机建筑的维修状态，`on` 必须是布尔值，返回 `on`、`building_ids`、`submitted`。这是原生维修开关：开启后建筑持续消耗资金并逐步恢复生命值，关闭后停止，两者都不立即改变血量，因此结果要靠后续观测确认。状态是显式的，重复发送同一状态不会把维修反转；`building_ids` 的校验同 `sell_buildings`。建筑修满后维修会自行结束，此时再发 `on=true` 不会让它继续扣款。

### `set_primary_factory(*, building_id)`

把一栋本机建筑设为它所在产线的主工厂，返回 `building_id`、`submitted`。**不需要也不能指定产线**：引擎按建筑类型自行推断，并决定这栋建筑能否成为主工厂，不能时命令直接报错。新造的单位从主工厂出发，因此这项设置会影响后续生产的位置，而不是修改已有单位。

设置后产线归属会跟着变化。`get_production_state` 的 `line` 是从主工厂指针反推的，切换后某条线的在产物品可能表现为「消失」而不是「搬家」；确认方法是重新查询 `is_primary_factory` 与产线状态，不要只凭一次读数下结论。

### `set_rally_point(*, building_id, x, y)`

移动一座本机工厂的集结点，返回 `building_id`、`cell`、`submitted`。`x`、`y` 是地图格索引；发起方必须是当前可见、在地图上、属于本机的建筑，且地图格在范围内。

引擎把集结点当作**游戏事件**保存，而不是建筑属性，所以**没有可回读的状态**：设完之后无法通过查询确认，只能观察下一个出厂单位实际往哪走。同一座建筑可以反复设置，后一次覆盖前一次。

### `unload_building(*, building_id)`

让一座本机建筑释放它的驻军，返回 `building_id`、`submitted`。发起方是**建筑**而不是单位，所以单独成方法；卸运输载具用 `order_units(action="unload")`。

建筑必须在当前可见、在地图上、属于本机。撤出之后 `query_buildings` 的 `garrison.current` 会下降，这是确认结果的方式。

### `launch_superweapon(*, superweapon, x, y)`

对一格地图目标发射当前玩家已就绪的超级武器或支援技能，返回 `superweapon`、`cell`、`submitted`、`launched`。

`superweapon` 是类型序号 0–11，取自 `get_game_info` 的 `superweapons`。Python 层核对玩家持有该类型；引擎层还会检查已授予、未挂起和原生 `CanFire` 判定，再调用发射入口。拒绝时命令报错；成功回执中的 `launched` 是引擎发射调用的返回值，`submitted` 表示游戏循环已完成命令处理，二者都不保证目标上的效果已发生。

**只能指定格子，不能指定目标物体**：引擎的发射入口只接收格子和技能序号。目标格是否有效、效果是否生效，都要靠后续观察确认。

## 事件与通知

| 方向 | 方法 |
| --- | --- |
| 游戏事实 → Action | `subscribe_events(handler)`，返回取消函数 |
| Action → 宿主 | `notify_agent(*, notice, data=None, urgent=False, frame=None)` |

事件信封为 `{"event", "frame", "data", "interrupt"}`。回调在接收线程执行，必须快速返回；单个回调异常只记日志；每个回调收到独立副本。

**事件本身不会通知模型**，Action 必须在回调里显式调用 `notify_agent`。`notice` 非空且不超过 64 字符，`data` 为可 JSON 序列化的对象或 `null`，`urgent` 只是投递偏好，由宿主决定何时送达。`frame` 省略时使用上次观测到的帧号。

事件名与字段见[事件推送](../engine/events.md)。

## 由宿主管理的接口

以下方法不需要 Action 调用，列出只为避免误用：`attach_game()`、`start_events()`、`close()`、`set_notice_sink()`。连接、事件接收和通知出口由 MCP 服务或独立调用方负责；Action 拿到的实例已经接好。
