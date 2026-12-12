# Action 目录

> 本文件由 `scripts/gen_action_docs.py` 从 `src/ra2yr_agent/actions/` 生成，请勿手工编辑。
> 当前共 51 个 Action：29 个工具、22 个事件处理器。

## 工具

出现在 `tools/list`，可经 `tools/call` 调用。

| 名称 | 说明 | 参数 |
| --- | --- | --- |
| `list_buildable` | 查询当前玩家的可建造类型及其可用状态。结果里的 buildable 是引擎当前可建造类型总数，returned 是本次筛选后的条目数；frame 是本次查询前刷新到的帧；判定本身由引擎实时查询。永久不可造或前置/科技等级未满足的类型不会返回。 | `include_unavailable`（boolean, 默认 False）：是否同时返回已解锁但暂时不可建造的类型；永久不可造的类型不会返回；返回项的 available 表示当前能否建造，该参数只影响 returned 的条目。<br>`kind`（oneOf）：按类型分类筛选；省略或为 null 时不限制分类。分类不代表产线，不能据此判断生产能否并行。<br>`line`（oneOf）：按生产线筛选；省略或为 null 时不限制产线。 |
| `produce` | 为当前玩家提交一种类型的生产请求，接受后即返回，不等待生产完成。不同产线并行推进，同一产线内逐项排队，单位排在该产线已有物品之后。建筑一次只生产一个，放置后产线才能开始生产下一座。用 get_production_state 跟踪进度，用 list_buildable 查询可接受的类型。类型不在列表时，接口无法判断是名字错误还是前置/科技等级未满足。 | `type`（string, 必填）：要生产的类型标识或名称，取自 list_buildable。<br>`count`（integer, 默认 1）：请求生产的数量；建筑只能请求一座。confirmed 是引擎接受的数量，不表示资金足够或生产完成；资金不足由产线 on_hold 表现。 |
| `place_query` | 只读查询：让引擎判断这些格能否放下指定建筑，不实际放置。返回合法格 legal、每格的 proximity、proximity_extra、can_place 判定，以及整块占地的逐格 cells（每格 green、shrouded、can_exist、reason；can_exist 是引擎逐格 CanThisExistHere 判定）；附 frame（查询前最近一次观测帧）。legal 要求三项全真；cells 只表示预览色块，不包含 can_place，不能单凭 green 判断可放；proximity=false（超出建造范围）时不返回 cells，verdict 的 reason 为 out_of_range。 | `type`（string, 必填）：待放置建筑的类型标识或名称。<br>`cells`（array, 必填）：候选格列表，每项是 [x, y] 地图格坐标，不是引擎坐标；一次最多 1024 格。 |
| `place_building` | 在指定地图格放置 get_production_state 中已完工、等待放置的建筑。整块占地由引擎判定；坐标必填，不自动选址。该格不可放时返回 proximity、proximity_extra、can_place 以及逐格 cells 颜色。 | `type`（string, 必填）：待放置建筑的类型标识或名称。<br>`x`（integer, 必填）：放置位置的地图格横坐标，不是引擎坐标。<br>`y`（integer, 必填）：放置位置的地图格纵坐标，不是引擎坐标。 |
| `control_production` | 控制当前玩家的一条产线，并返回更新后的产线状态。cancel_current 要求存在在产物品；suspend/resume 针对在产物品，重复同向调用不会反转。多人对局通过引擎网络事件同步。 | `action`（enum, 必填）：产线操作：suspend 暂停在产物品，resume 恢复生产，cancel_current 取消在产物品；多人通过引擎网络事件同步。<br>`line`（enum, 必填）：要操作的生产线。 |
| `list_actions` | 列出本席位当前运行中的 Action 实例，以及最近结束的实例（可选）。每项含 instance、action_id、触发来源、父实例、状态、开始/结束帧、结果或错误。调用某个 Action 本身就是启动它；用 stop_action 停止。 | `include_finished`（boolean, 默认 False）：是否同时返回最近结束的实例（默认只看运行中）。 |
| `stop_action` | 停止一个正在运行的 Action 实例，并级联取消它启动的子实例。实例已结束或已取消时是幂等的，直接返回当前状态；停止不存在的实例会报错。 | `instance`（string, 必填）：list_actions 返回的实例 ID。 |
| `get_game_info` | 读取对局阶段、帧号及公开的玩家名单、国家和败北状态。未知出生位置返回 null。 | 无 |
| `get_player_state` | 只读取当前玩家的身份、资金、电力与地图信标；未进入对局时 player=null。beacons 只包含自己与盟友的信标，slot 是删除或改字的句柄。 | 无 |
| `query_units` | 检查当前帧并查询已观测单位，各筛选条件取交集。不可见记录只保留最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。 | `id`（integer \| null）：按 query_units 返回的观测 ID 筛选；省略或为 null 时不限制 ID。不要自行构造或跨会话沿用 ID。<br>`type_name`（string \| null）：按类型键筛选：接受规则 ID、英文显示名和单位中文名，大小写不敏感；中文名可能命中多个类型。省略或为 null 时不限制类型。<br>`owner`（integer \| string \| null）：按归属筛选：self 表示本机玩家，玩家编号来自 get_game_info 的 house_id；House 编号可写数字或纯数字字符串；省略或为 null 时不限制归属。<br>`visible`（boolean \| null, 默认 True）：按当前可见性筛选：true 只返回当前可见记录，false 只返回最后可见的历史记录，null 不限制可见性。<br>`fields`（array \| null）：选择返回字段；省略或为 null 时返回精简字段，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。显式指定字段时自动补上 id、visible、observed_frame。 |
| `query_buildings` | 检查当前帧并查询已观测建筑；建筑任一实际占地格可见即视为当前可见，各筛选条件取交集。不可见记录只保留最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。 | `id`（integer \| null）：按 query_buildings 返回的观测 ID 筛选；省略或为 null 时不限制 ID。不要自行构造或跨会话沿用 ID。<br>`type_name`（string \| null）：按类型键筛选：接受规则 ID 和英文显示名，大小写不敏感。省略或为 null 时不限制类型。<br>`owner`（integer \| string \| null）：按归属筛选：self 表示本机玩家，玩家编号来自 get_game_info 的 house_id；House 编号可写数字或纯数字字符串；省略或为 null 时不限制归属。<br>`visible`（boolean \| null, 默认 True）：按当前可见性筛选：true 只返回当前可见记录，false 只返回最后可见的历史记录，null 不限制可见性。<br>`fields`（array \| null）：选择返回字段；省略或为 null 时返回精简字段，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。显式指定字段时自动补上 id、visible、observed_frame。 |
| `get_map_cells` | 读取本机玩家所见的一块矩形地图区域，一次最多读取 1024 格。shrouded 格子尚未探索，只提供坐标和未探索标志，不猜测地形；visible 与 shrouded 都是该格的原始探索位，互为反值。passability 不是单位能否进入的判定。 | `x`（integer, 必填）：矩形起点的地图格横坐标，不是引擎坐标。<br>`y`（integer, 必填）：矩形起点的地图格纵坐标，不是引擎坐标。<br>`width`（integer, 默认 1）：矩形沿横坐标方向覆盖的格数。<br>`height`（integer, 默认 1）：矩形沿纵坐标方向覆盖的格数。<br>`fields`（array \| null）：选择返回字段；省略或为 null 时返回 land_type、shrouded 和 visible，使用 fields=["*"] 时返回全部字段，不能与其他字段混用。每格始终带有 x、y、shrouded。 |
| `get_production_state` | 按侧边栏顺序返回当前玩家的六条产线。has_factory 表示产线当前是否活跃；空闲产线仍会列出，current=null。current 是在产物品，queue 是后续队列，progress 向 total 递增，ready_to_place 表示建筑已完工、等待 place_building 放置。 | 无 |
| `order_units_to_cell` | 向当前观测到且属于本机玩家的单位下达地图格命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不代表到达或攻击成功；提交结果未知时不要整批重发。 | `unit_ids`（array）：接受命令的单位观测 ID，来自 query_units。<br>`group`（string）：接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。<br>`action`（enum, 必填）：地图格操作：move 移动，attack_move 沿途交战并移动，attack_ground 攻击地图格本身，适用于没有可选对象目标时。<br>`x`（integer, 必填）：目标地图格横坐标，不是引擎坐标。<br>`y`（integer, 必填）：目标地图格纵坐标，不是引擎坐标。 |
| `order_units_to_target` | 向当前观测到且属于本机玩家的单位下达对象目标命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不代表攻击、占领、维修或进入成功；需后续观测确认，提交结果未知时不要整批重发。 | `unit_ids`（array）：接受命令的单位观测 ID，来自 query_units。<br>`group`（string）：接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。<br>`action`（enum, 必填）：对象操作：attack 攻击；capture、repair 让工程师进入目标，由游戏判定实际占领或维修效果；enter 进入运输载具或驻军建筑，效果由目标类型决定；guard 保护友方目标。<br>`target_id`（integer, 必填）：当前观测到的目标单位或建筑 ID，来自 query_units 或 query_buildings。 |
| `order_units` | 向当前观测到且属于本机玩家的单位下达无需目标或目的地的命令。unit_ids 与 group 必须且只能提供一个。回执只确认下令，不保证动作完成；提交结果未知时不要整批重发。 | `unit_ids`（array）：接受命令的单位观测 ID，来自 query_units。<br>`group`（string）：接受命令的会话分组名称，由 set_group 设置；失效成员会被跳过并报告，全部不可用时不下令。<br>`action`（enum, 必填）：单位操作：stop 停止，但不保证立即中断正在进行的部署或进入；deploy 部署；unload 由运输载具卸下载员；guard 原地警戒，可让矿车恢复采矿；scatter 散开。 |
| `sell_buildings` | 出售当前观测到且属于本机玩家的建筑。每座建筑能否出售由游戏决定；建筑消失和资金到账发生在回执之后，需后续观测确认。 | `building_ids`（array, 必填）：要出售的建筑观测 ID，来自 query_buildings。 |
| `redeploy_building` | 将一座当前观测到且属于本机玩家的已展开建筑回收成单位并派往地图格。仅适用于能回收成单位的建筑；新单位在随后几帧才出现，需要重新观测后再向它下令。依赖游戏的基地车可回收选项，本运行时会启用该选项。 | `building_id`（integer, 必填）：要回收的建筑观测 ID，来自 query_buildings。<br>`x`（integer, 必填）：回收后前往的地图格横坐标，不是引擎坐标。<br>`y`（integer, 必填）：回收后前往的地图格纵坐标，不是引擎坐标。 |
| `set_building_repair` | 设置当前观测到且属于本机玩家的建筑的维修状态。维修持续消耗资金并逐步恢复生命值，修满后自行结束；回执不代表血量已恢复，需后续观测确认。 | `building_ids`（array, 必填）：要设置维修状态的建筑观测 ID，来自 query_buildings。<br>`on`（boolean, 必填）：true 开启维修，false 停止维修；重复设置同一状态不会反转开关。 |
| `set_primary_factory` | 将一座当前观测到且属于本机玩家的建筑设为其产线的主工厂，影响后续单位的出厂位置。只设置、不取消：建筑已经是主工厂时返回 changed=false 且不发送引擎事件；无法担任主工厂的建筑会被拒绝。需后续查询 is_primary_factory 和产线状态确认。 | `building_id`（integer, 必填）：要设为主工厂的建筑观测 ID，来自 query_buildings。 |
| `set_rally_point` | 设置一座当前观测到且属于本机玩家的工厂的集结点；可用 query_buildings 的 rally_point 回读（可能滞后一帧；null 表示未知，不等于没有集结点）。 | `building_id`（integer, 必填）：要设置集结点的工厂建筑观测 ID，来自 query_buildings。<br>`x`（integer, 必填）：集结点的地图格横坐标，不是引擎坐标。<br>`y`（integer, 必填）：集结点的地图格纵坐标，不是引擎坐标。 |
| `unload_building` | 让一座当前观测到且属于本机玩家的建筑释放驻军，需后续查询 garrison 确认。运输载具卸载请改用 order_units，指定 action=unload。 | `building_id`（integer, 必填）：要释放驻军的建筑观测 ID，来自 query_buildings。 |
| `set_group` | 将一组当前观测到且属于本机玩家的单位命名，之后单位命令可用 group 代替重复传入 unit_ids。分组仅存在于当前会话；重启或新对局后旧 ID 失效，下令工具会跳过并报告。若已有同名分组，则替换它。 | `name`（string, 必填）：要创建或替换的会话分组名称。<br>`unit_ids`（array, 必填）：分组成员的单位观测 ID，来自 query_units。 |
| `query_groups` | 列出会话中的分组及每个成员当前是否有效。单位被摧毁、离开地图或不再被观测到时，成员会变为无效；可用 set_group 重建分组。 | 无 |
| `clear_group` | 移除一个会话分组的记录，不改变其中单位已有的命令。名称不存在时会在结果中说明，不作为错误处理。 | `name`（string, 必填）：要移除的会话分组名称。 |
| `place_beacon` | 在当前玩家的地图格放置一个信标，返回引擎填入的 slot 与该格坐标。仅 LAN/Internet 对局可用：单人、战役和遭遇战没有其他席位能看到信标，会直接报错。每名玩家最多 3 个，满了要先删除。放置会广播给其他席位并触发接收方的雷达事件；回执只确认引擎已创建，盟友是否已看到要用 get_player_state 的 beacons 回读。 | `cell_x`（integer, 必填）：信标所在的地图格横坐标，不是引擎坐标。<br>`cell_y`（integer, 必填）：信标所在的地图格纵坐标，不是引擎坐标。 |
| `remove_beacon` | 删除当前玩家的一个信标并广播删除。用 slot 或 cell_x/cell_y 指定，二者互斥；都不给时只在玩家仅有一个信标时生效，有多个会要求改用 slot。只能删除自己的信标，别人的信标无法删除。删除后槽位立即释放，用 get_player_state 的 beacons 确认结果。 | `slot`（integer）：要删除的信标槽位 0–2，来自 get_player_state 的 beacons[].slot。<br>`cell_x`（integer）：按位置指定时的地图格横坐标；该格必须恰好有 1 个自己的信标。<br>`cell_y`（integer）：按位置指定时的地图格纵坐标；该格必须恰好有 1 个自己的信标。 |
| `set_beacon_text` | 设置当前玩家的一个信标的文字并广播给其他席位。用 slot 或 cell_x/cell_y 指定，二者互斥；都不给时只在玩家仅有一个信标时生效。文字按 UTF-16 编码单元计数，上限 127，超出时整条命令报错而不是截断；空串表示清除文字，换行和 NUL 不允许。只能修改自己的信标。 | `text`（string, 必填）：要显示的信标文字，可为空串表示清除；按 UTF-16 编码单元计数，最多 127 个。<br>`slot`（integer）：要修改的信标槽位 0–2，来自 get_player_state 的 beacons[].slot。<br>`cell_x`（integer）：按位置指定时的地图格横坐标；该格必须恰好有 1 个自己的信标。<br>`cell_y`（integer）：按位置指定时的地图格纵坐标；该格必须恰好有 1 个自己的信标。 |
| `remove_all_beacons` | 删除当前玩家的全部信标（最多 3 个），逐个广播删除；没有自己的信标时返回空列表而不是报错。中途失败时可能已经删掉一部分，需要用 get_player_state 的 beacons 重新核对，不要整批重试。 | 无 |

## 事件处理器

不进入 `tools/list`，也经 `tools/call` 调用时会返回 unknown tool。

| 名称 | 说明 | 订阅的事件 |
| --- | --- | --- |
| `building_ready` | Notify the model when one of its buildings is ready to place. | `building_ready_to_place` |
| `unit_lost` | Notify the model when a unit is lost. | `unit_lost` |
| `player_defeated` | Notify the model when a player is defeated; urgent for the local player. | `player_defeated` |
| `match_lifecycle` | Notify the model when a match loads, starts or ends; urgent on ending. | `match_loading`<br>`match_started`<br>`match_ended` |
| `unit_ready` | Notify the model when a unit finishes production in its factory. | `unit_ready` |
| `low_power` | Notify the model when local power runs short or recovers. | `low_power`<br>`power_restored` |
| `production_out_of_funds` | Notify the model when a production line stops for lack of funds or resumes. | `production_out_of_funds`<br>`production_funds_restored` |
| `building_under_attack` | Notify the model when one of its buildings is attacked. | `building_under_attack` |
| `harvester_under_attack` | Notify the model when one of its harvesters is attacked. | `harvester_under_attack` |
| `building_destroyed` | Notify the model when one of its buildings is destroyed. | `building_destroyed` |
| `superweapon_ready` | Notify the model when one of its superweapons or skills is ready. | `superweapon_ready` |
| `superweapon_launched` | Notify the model when any player fires a superweapon; the target is not known yet. | `superweapon_launched` |
| `unit_delivered` | Notify the model when a produced unit actually leaves its factory. | `unit_delivered` |
| `match_outcome` | Notify the model when a win/loss is decided, before scene exit. | `match_outcome` |
| `funds_low` | Notify the model when available funds fall below 100 with a production line. | `funds_low` |
| `building_captured` | Notify the model when a building changes owner via engineer capture. | `building_captured` |
| `building_infiltrated` | Notify the model when an infiltration succeeds; effect may still be unknown. | `building_infiltrated` |
| `superweapon_detected` | Notify the model when an enemy superweapon building is detected. | `superweapon_detected` |
| `building_sold` | Notify the model when one of its buildings is sold. | `building_sold` |
| `unit_promoted` | Notify the model when one of its units gains a rank. | `unit_promoted` |
| `production_ui` | Notify the model about local sidebar production feedback. | `production_started`<br>`production_held`<br>`production_canceled`<br>`production_refused` |
| `superweapon_activated` | Notify the model when a superweapon effect lands, with the target cell. | `radar_event` |
