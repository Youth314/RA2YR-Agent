# Action 目录

> 本文件由 `scripts/gen_action_docs.py` 从 `src/ra2yr_agent/actions/` 生成，请勿手工编辑。
> 当前共 37 个 Action：25 个工具、12 个事件处理器。

## 工具

出现在 `tools/list`，可经 `tools/call` 调用。

| 名称 | 说明 | 参数 |
| --- | --- | --- |
| `refresh_state` | 探测游戏帧，按帧号和玩家名单变化刷新共享观测，也可用 force=true 强制刷新。 | `force`（boolean, 默认 False） |
| `get_game_info` | 读取对局阶段、帧号及公开的玩家名单、国家和败北状态。未知出生位置返回 null。 | 无 |
| `get_player_state` | 只读取当前玩家的身份、资金和电力；未进入对局时 player=null。 | 无 |
| `query_units` | 检查当前帧，按 ID、英文类型名、归属和可见性查询观测池。不可见记录是最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。省略 fields 返回精简字段；fields=["*"] 返回全部字段；显式指定字段时还会自动补上 id、visible、observed_frame。 | `id`（integer | null）<br>`type_name`（string | null）<br>`owner`（oneOf）<br>`visible`（boolean | null, 默认 True）<br>`fields`（array | null） |
| `query_buildings` | 检查当前帧，按 ID、英文类型名、归属和可见性查询观测池。不可见记录是最后可见状态，对象可能已被摧毁，不能当作隐藏对象的实时数据。省略 fields 返回精简字段；fields=["*"] 返回全部字段；显式指定字段时还会自动补上 id、visible、observed_frame。 | `id`（integer | null）<br>`type_name`（string | null）<br>`owner`（oneOf）<br>`visible`（boolean | null, 默认 True）<br>`fields`（array | null） |
| `get_map_cells` | 读取本机玩家所见的一块矩形地图区域，1×1 即单格。默认返回 land_type 和 shrouded，其他字段需显式指定。shrouded 格子尚未探索，只提供坐标和未探索标志，不猜测地形。passability 是引擎原始值，不是单位能否进入的判定。 | `x`（integer, 必填）<br>`y`（integer, 必填）<br>`width`（integer, 默认 1）<br>`height`（integer, 默认 1）<br>`fields`（array | null） |
| `get_production_state` | 按侧边栏顺序返回当前玩家的六条产线。产线只在使用中关联工厂，因此 has_factory 表示该产线当前是否活跃；空闲产线仍会列出，current=null。current 是在产物品，queue 是后续队列，progress 向 total 递增，ready_to_place 表示建筑已完工、等待 place_building 放置。 | 无 |
| `list_buildable` | 询问引擎当前玩家现在可建造的类型。判定来自游戏自身的 CanBuild 检查，不只依据前置条件；include_unavailable 还会返回已解锁但暂时不可建造的类型。line 表示产线：不同产线并行推进，同一产线逐项排队。 | `include_unavailable`（boolean, 默认 False）<br>`kind`（oneOf）<br>`line`（oneOf） |
| `produce` | 为当前玩家提交一种类型的生产请求，引擎接受后即返回，不等待生产完成。单位排在该产线已有物品之后；建筑一次只生产一个，放置后产线才能开始生产下一座。用 get_production_state 跟踪进度，用 list_buildable 查询可接受的类型。 | `type`（string, 必填）<br>`count`（integer, 默认 1） |
| `place_building` | 在合法地图格放置已完工的建筑。省略 x、y 时，服务从玩家基地中心向外搜索，由引擎选择第一个合法格；指定 x、y 时，若引擎允许，就在对应地图格索引处放置。只能放置 get_production_state 中已完工、等待放置的建筑。 | `type`（string, 必填）<br>`x`（integer | null）<br>`y`（integer | null） |
| `control_production` | 控制当前玩家的一条产线。suspend、resume 分别暂停和恢复，cancel_current 取消在产物品，remove_queued 从队列移除指定类型的 count 个物品。返回更新后的产线状态。 | `action`（enum, 必填）<br>`line`（enum, 必填）<br>`type`（string | null）<br>`count`（integer, 默认 1） |
| `order_units_to_cell` | 向当前观测到且属于本机玩家的单位下达 move、attack_move 命令，单位 ID 来自 query_units。x、y 是地图格索引，不是引擎坐标。action=attack_ground 用于没有可选对象目标时攻击地图格本身。 | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `order_units_to_target` | 向当前观测到且属于本机玩家的单位下达 attack、capture、repair、enter 命令，单位 ID 来自 query_units。target_id 指向当前观测到的单位或建筑。capture、repair 都使用工程师进入或占领任务，由游戏决定实际维修还是占领。enter 用于进入运输载具或驻军建筑，按游戏为该目标计算的原生动作派发，效果由目标类型决定。action=guard 保护友方目标，对应游戏中的保护光标。 | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填）<br>`target_id`（integer, 必填） |
| `order_units` | 向当前观测到且属于本机玩家的单位下达 stop、deploy、unload、guard、scatter 命令，单位 ID 来自 query_units。不需要目标或目的地。deploy 使用单位的原生部署动作；unload 让运输载具卸下载员；guard 使用与游戏警戒指令相同的区域警戒任务，可让矿车恢复采矿；scatter 让单位散开。 | `unit_ids`（array）<br>`group`（string）<br>`action`（enum, 必填） |
| `sell_buildings` | 出售当前观测到且属于本机玩家的建筑，建筑 ID 来自 query_buildings。每座建筑能否出售由游戏决定；建筑消失和资金到账发生在回执之后。 | `building_ids`（array, 必填） |
| `redeploy_building` | 将一座已展开的建筑回收成单位并派往地图格，等价于选中该建筑后点击空地。仅适用于能回收成单位的建筑。游戏会将回收排入队列，新单位在随后几帧才出现，需要重新观测后再向它下令。依赖游戏的基地车可回收选项，本运行时会启用该选项。 | `building_id`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `set_building_repair` | 设置当前观测到且属于本机玩家的建筑的维修状态，建筑 ID 来自 query_buildings。维修会持续消耗资金并逐步恢复生命值。 | `building_ids`（array, 必填）<br>`on`（boolean, 必填） |
| `set_primary_factory` | 将一座当前观测到且属于本机玩家的建筑设为其产线的主工厂，建筑 ID 来自 query_buildings。引擎根据建筑类型确定产线，并拒绝无法担任主工厂的建筑。 | `building_id`（integer, 必填） |
| `set_rally_point` | 设置一座当前观测到且属于本机玩家的工厂的集结点，使用 query_buildings 返回的建筑 ID 和地图格坐标。引擎没有可读取的集结点状态，需要观察下一个出厂单位的去向来确认。 | `building_id`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `unload_building` | 让一座当前观测到且属于本机玩家的建筑释放驻军，建筑 ID 来自 query_buildings。运输载具卸载请改用 order_units，指定 action=unload。 | `building_id`（integer, 必填） |
| `launch_superweapon` | 向地图格派发当前玩家的一项超级武器或支援技能，包括核弹、闪电风暴、铁幕，以及引擎同样归为此类的伞兵、侦察机、力场护盾。类型序号来自 get_game_info 中玩家的 superweapons；目标必须是地图格，不能是单位或建筑。能否发射由引擎判定，派发回执不代表效果已生效。类型 3、4 请改用 launch_chronosphere，同时指定源区域和目标区域坐标。 | `superweapon`（integer, 必填）<br>`x`（integer, 必填）<br>`y`（integer, 必填） |
| `launch_chronosphere` | 在同一条命令中派发超时空传送的源区域和目标区域两阶段。四个坐标均为地图格索引。仅支持本地单人对局；选择源区域前会校验两处坐标和原生阶段依赖。回执只确认阶段派发，不保证传送成功，需要随后观测单位位置。失败时可能已有部分操作派发，或提交结果未知，绝不自动重试。 | `source_x`（integer, 必填）<br>`source_y`（integer, 必填）<br>`target_x`（integer, 必填）<br>`target_y`（integer, 必填） |
| `set_group` | 将一组当前观测到且属于本机玩家的单位命名，之后单位命令可用 group 代替重复传入 unit_ids。分组仅存在于当前会话；重启或新对局后旧 ID 失效，下令工具会跳过并报告。若已有同名分组，则替换它。 | `name`（string, 必填）<br>`unit_ids`（array, 必填） |
| `query_groups` | 列出会话中的分组及每个成员当前是否有效。单位被摧毁、离开地图或不再被观测到时，成员会变为无效；可用 set_group 重建分组。 | 无 |
| `clear_group` | 移除一个会话分组的记录，不改变其中单位已有的命令。名称不存在时会在结果中说明，不作为错误处理。 | `name`（string, 必填） |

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
