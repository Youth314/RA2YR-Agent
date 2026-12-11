# Action 可调用的接口

Action 通过宿主传入的 `EnginePort` 实例调用游戏，所有方法使用关键字参数，返回可 JSON 序列化的字典。本文只描述调用面；返回形态、枚举写法和错误类型见 [约定](conventions.md)。

维护这些接口时，还需按[接口修改指引](../engine/README.md#修改接口时)检查本地学习扩展的兼容性；接口文档更新不会自动修改本地 Action。

## 观测

### `get_game_info()`

返回对局阶段、帧号、会话模式和公开玩家名单。玩家项含 `house_id`、`name`、`country_id`、`alive`、`defeated`、`current_player`、`start_credits`、`is_human_player`、`color`、`color_scheme`、`superweapons`；`color` 是 `{"r","g","b"}`，`color_scheme` 是引擎配色索引；出生位置、起始格、队伍当前恒为 `null` 并列入 `unavailable_fields`。名单包含中立与特殊 House，不能据此统计参赛人数。

`game_mode` 是引擎的会话模式名：`campaign`、`lan`、`internet`、`skirmish`，未知值或尚未选择模式时为 `null`。它决定引擎是否广播信标等联机专属状态，不是观战或席位信息。

`superweapons` 是每个玩家持有的超级武器与支援技能列表，每项含 `type`（0–11）、`id` 与充能字段 `charged`、`on_hold`、`charge_remaining_frames`、`recharge_frames`。六类超武（0 核弹、1 铁幕、2 闪电风暴、3/4 超时空、7 心灵控制器、9 基因突变器）对所有玩家可见；支援技能（5/6 伞兵、8 间谍机、10 电力护盾、11 心灵探测）只在本机行返回。引擎在 `SuperWeaponType` 里把「超级武器」和「支援技能」当作同一类东西。

每次快照替换各玩家的超武列表，只投影当前已授予的类型，不保留历史条目。剩余时间以模拟帧计，不是固定的墙钟秒数；`on_hold=true` 时可能因低电暂停充能。`charged` 与 `on_hold` 独立，例如已就绪的超时空可以在断电时同时为真。查询描述观测帧的状态，实际能否发射仍由引擎在执行命令时判定。

`match_scores` 是结算画面的统计：`winner_index` 与 `players` 列表，每项含 `name`、`color_scheme`、`alive`、`kills`、`lost`、`built`、`score`。`color_scheme` 是引擎解析后的配色方案索引，不是 `spawn.ini` 里的大厅颜色槽位，两者编号不同。它由引擎在对局结束后生成，因此对局进行中恒为 `null`；跳过结算画面（`spawn.ini` 的 `SkipScoreScreen`，默认关闭）或不等结算直接退出时同样为 `null`。列表按引擎的结算表顺序排列，没有 `house_id`。分数由引擎计算，重算会改变它的随机序列，所以这里只读不重建。

### `get_player_state()`

只返回本机玩家的身份与经济：`house_id`、`name`、`country_id`、`money`、`power.output`、`power.drain`、`start_credits`、`is_human_player`、`defeated`。未进入对局时 `player` 为 `null`，不是错误。

`beacons` 是本机持有的地图信标列表，每项含 `slot`（0–2）、`cell_x`、`cell_y`、`cell_z`、`owner_index`、`mine`、`allied`、`text`。只返回自己与盟友的信标；引擎在每个客户端都保留敌方信标对象，但不绘制它们，所以这里也不返回，避免暴露被隐藏的位置。`text` 是引擎 UTF-16 文本的 UTF-8 投影，空串表示没有留言。列表在每次刷新时重建，`slot` 是唯一可用于删除或改字的句柄，`cell_*` 只用于展示和按位置指定。

### `query_units(...)` 与 `query_buildings(...)`

两者参数相同，条件取交集：`id`、`type_name`（精确英文名）、`owner`（`"self"` 或 House 编号）、`visible`、`fields`。默认返回精简字段集，`fields=["*"]` 返回全部；显式列字段时会自动补 `id`、`visible`、`observed_frame`。

- `id` 是本实例分配的不透明观测 ID，单位与建筑共用同一编号空间。
- `type_id` 是规则 ID（如 `GAPOWR`），与 `list_buildable` 返回的 `type_id` 同名可比对；`type_name` 是显示名。
- `type_name` 过滤接受 `type_id`、英文显示名和单位中文名，大小写不敏感；优先级为 `type_id` > 英文名 > 中文名。中文名可能对应多个类型，此时返回全部匹配项。
- `owner` 过滤的 House 编号可写整数或纯数字字符串（工具调用层可能把 `0` 写成 `"0"`）；两者等价，推荐整数。
- `type_name_zh` 只对单位提供；建筑不返回该字段，请求它会报错。
- `visible=false` 的行是曾观测、当前不可见的最后状态，可能已被摧毁，不能当作实时数据。
- 对象可见性使用原生 `Mapped` 位并复现地形高度投影；不能直接拿对象地面格判断。己方 MCV 也可能位于高于地面的格，查询会按投影后的格判定。
- `visible` 是经过高度投影后的当前可见性；`shrouded` 是地面格的原始 `Mapped` 位，两者不是同一个坐标口径。建筑按任一实际占地格判断，`position` 仍是中心格，可能仍在未探索区。
- 建筑多 `garrison` 字段，单位多 `mission`、`veterancy`、`deployed`、`deploying`；投影不适用的字段会报错。
- 敌方内部状态不返回：`mission`、`veterancy`、`passengers`、`garrison`、`being_repaired`、`is_primary_factory` 对非本机对象为 `null`；`health`、`weapon`、`position` 等外形可见信息保留。`deployed`/`deploying` 来自 `UnitClass`，步兵恒为 `false`；`undeploying` 引擎未导出。
- 建筑另可点名 `being_repaired`，表示引擎当前的维修状态；它不在默认字段集里，需要 `fields=["being_repaired"]` 或 `fields=["*"]` 才会返回。它表示「正在修」，不是玩家把开关拨到了开：建筑满血后引擎会自行清除这个标记。
- 建筑还可点名 `is_primary_factory`，表示这栋建筑当前是否是所在产线的主工厂；同样不在默认字段集里。
- 建筑可点名 `rally_point`：本机建筑的集结点 `{"x", "y"}`，非本机或引擎没有 Cell focus 时为 `null`；集结点通过异步事件写入，回读可能滞后一帧，`null` 也不等于没有集结点。
- 单位可点名 `passengers`（`current` 载员数与 `maximum` 容量）和 `inside_transport`。载具用它判断还能不能装人；`inside_transport` 说明这个单位自己正待在别的载具里。已经上车的单位不再出现在可见列表里，但它的编号仍然保留，会话分组里标记为 `unobserved`；要看装了几个人读载具的 `passengers.current`。
- 单位还可点名 `passenger_types`：载具里载员的类型列表，按装车顺序。只对本机载具返回；敌方一律 `null`。列表长度必须与 `passengers.current` 一致，否则也返回 `null` 而不是截断列表；空载具返回 `[]`。
- 单位可点名 `weapon`：引擎当前武器槽 `{"index", "id", "name"}`。只有带炮塔（`turret_count>0`）或盖特机炮的单位才有稳定的当前槽；普通单位按目标临时切换武器，返回 `null`。精英单位优先取精英武器表。这是外形可见的信息，敌方单位同样返回。
- 没有分页或数量上限参数，不静默截断。

### `get_map_cells(*, x, y, width=1, height=1, fields=None)`

读一块矩形地图区域，`1×1` 就是单格。默认给 `land_type`、`shrouded` 和 `visible`；每行恒带 `x`、`y`、`shrouded`，其余字段按 `fields` 点名，`fields=["*"]` 给全部。

- `width`、`height` 各为 1–64，且一次最多 1024 格；越界或超限直接报错，不截断。
- `shrouded=true` 是玩家还没探索过的地形，这类格子只返回坐标和标志，其他字段一律 `null`，不会猜地形。
- `shrouded` 与 `visible` 都是地面格的原始 `Mapped` 位，互为反值：`visible` 表示该格已探索。这是格子自身的数据，不按地形高度投影；单位、建筑是否登记另按绘制位置判断，见[引擎说明](../engine/README.md#对象池与可见性)。`shroud_state` 是引擎原始遮蔽计数，仅作诊断，不能替代 `Mapped`。
- `land_type` 用引擎枚举渲染成 `{"value", "name"}`；`passability` 是引擎原始值，不是「单位能否进入」的判定，默认不返回。
- `overlay_type` 用运行时 overlay 目录把原始 `overlay_type_index` 渲染成 `{"id", "name"}`（如 `TROCK02` / `Clear Rock #2`）；目录缺失、索引为负或未知时为 `null`。它只描述 overlay 名称，不能单独判断高架桥面/桥墩（那需要格子的 `CellFlags`）或维修小屋（那是 `CABHUT` 建筑）。
- 地图快照与 `frame` 分别读取，不保证同一帧；需要严格同帧时以 `frame` 和后续复核为准。

## 生产

生产与放置接口的 `type` 接受 `type_id` 或英文显示名，大小写不敏感；英文名歧义时报错，建议使用 `type_id`；中文名只用于查询过滤。

### `list_buildable(*, include_unavailable=False, kind=None, line=None)`

询问引擎当前可建造的类型，判定来自游戏自身 `CanBuild`。每项含 `type_id`、`type_name`、`kind`、`line`、`cost`、`tech_level`、`available`；`frame` 是本次查询前刷新到的帧；判定本身由引擎实时查询。结果里的 `buildable` 是引擎当前可建造类型总数，`returned` 是本次筛选后的条目数；`include_unavailable=true` 会带上已解锁但暂时不可造的类型，只影响 `returned`。永久不可造或前置/科技等级未满足的类型不会出现在结果里，即使 `include_unavailable=true`；`produce` 无法从该列表区分名字错误与前置未满足。

`available` 是引擎 `CanBuild` 的原始判定，不是本接口按已建数量自行统计；`BuildLimit` 达上限、当前生产状态或其他引擎条件都可能让它为 `false`。`BuildLimit` 为负数时表示可亲手建造的绝对次数（如 `-1` 等于一次），不是无限制；未设置时才是引擎默认的极大值。

产线取值：`structures`、`defense`、`infantry`、`vehicles`、`naval`、`aircraft`。不同产线并行推进，同一条产线内串行排队；`kind` 是显示分类，不能用来判断并行性。

### `get_production_state()`

返回本机六条产线，按侧边栏顺序：`line`、`has_factory`、`current`、`queue`、`ready_to_place`、`on_hold`、`paused`。`current` 含 `type_id`、`type_name`、`progress`、`total`；`ready_to_place` 表示建筑已完工等待 `place_building`；`on_hold` 是引擎因资金不足自动暂停；`paused` 只表示玩家主动暂停了在产物品。

### `produce(*, type, count=1)`

提交生产请求，返回 `line`、`type_id`、`type_name`、`requested`、`confirmed`、`cost_each`。`confirmed` 是引擎实际接受的条数；只要命令没有报错就与 `requested` 相同，不代表资金足够或生产能够完成。资金不足不会在提交时拒绝，而会由产线 `on_hold` 和 `production_out_of_funds` 事件表现；需要资金策略时，由调用方用 `cost_each` 与 `get_player_state().money` 自行判断。建筑一次只能造一个，`count` 必须为 1，产线已有在产物时再下单会被拒绝。`count` 上限 64。

### `place_query(*, type, cells)`

只读查询：让引擎判断 `cells`（每项 `[x, y]` 地图格索引，一次最多 1024 格）能否放下该建筑，不实际放置。返回 `legal`（合法的格）和 `verdicts`（逐格的 `proximity`、`proximity_extra`、`can_place` 与整块占地的 `cells`），并附 `frame`（本次查询前最近一次观测帧）。`legal` 要求 `proximity`、`proximity_extra` 与 `can_place` 三项全真；`cells` 每项给出该格在预览中的 `green`、`shrouded`、`can_exist` 与 `reason`（`can_exist` 是引擎逐格 `CanThisExistHere` 判定，覆盖对象、覆盖物/墙、斜坡和地形可建），只表示预览色块，不包含 `can_place`；`proximity=false`（超出建造范围）时整块 footprint 已判红，`cells` 为空，`verdicts[].reason` 为 `out_of_range`。查询在引擎当前帧执行，`frame` 只是观测基准。

### `place_building(*, type, x, y)`

在指定地图格放置已完工的建筑，返回 `type_id`、`type_name`、`cell`、`position`、`placed`。坐标必填，不做自动选址；整块占地由引擎判定。该格不可放时直接报错，并给出 `proximity`、`proximity_extra`、`can_place` 与逐格 `cells`。

### `control_production(*, action, line)`

单条产线控制：`suspend`、`resume`、`cancel_current`，都要求该产线确实在产。`suspend`/`resume` 重复同向调用不会反转，已完成待放置的建筑不能暂停或恢复。多人对局通过引擎网络事件提交：`cancel_current` 使用 `Abandon`，`suspend`/`resume` 使用 `Suspend`，不再直接修改本地工厂。返回该产线最新状态并附带 `changed`。

## 单位命令

三组接口按目标形状划分，返回同一形状的回执：

| 方法 | `action` | 目标 |
| --- | --- | --- |
| `order_units_to_cell(*, unit_ids, action, x, y)` | `move`、`attack_move`、`attack_ground` | 地图格索引 |
| `order_units_to_target(*, unit_ids, action, target_id)` | `attack`、`capture`、`repair`、`enter` | 观测到的单位或建筑 ID |
| `order_units(*, unit_ids, action)` | `stop`、`deploy`、`unload`、`guard`、`scatter` | 无 |

- `unit_ids` 来自 `query_units`，必须非空、无重复；源必须当前可见、存活、在地图上，且属于本机玩家。
- `attack_ground` 攻击指定的地图格本身，用于格上没有可选目标时；它和 `attack` 走同一个任务，区别只在目标是格子而不是对象。
- 命令下发前会强制刷新并重新核对身份；Python 侧解析失败的 ID 直接跳过，其余仍作为同一批发送。
- 批次里个别单位失效不会再拖垮整条命令：能下令的单位照常下发，回执的 `requested` 是请求数、`unit_ids` 是实际下发数，`skipped` 列出被跳过的单位和原因（`destroyed`、`out_of_sight`、`not_a_unit`、`not_owned`、`unavailable`）。快照后、引擎执行前失效的单位由引擎逐个补入 `skipped`，原因通常为 `unavailable`；全部失效时命令报错而不下发。目标在执行时失效仍会让整条命令失败。
- `submitted=true` 只表示游戏循环完成下令处理，不表示到达、命中和任务成功。
- 命令是 fire-and-forget：不等待结果、不自动重试。提交结果未知时不要整批重发。
- `capture` 与 `repair` 都走工程师进入建筑的原生任务，实际效果由引擎判定。驻军一座民房同样属于 `capture`：把目标变为我方与驻军是同一个原生任务，目标类型不同，结果不同。
- `enter` 经原生目标动作计算与界面点击分发进入运输载具或驻军建筑；不是直接设置 `Mission_Enter`。只允许原生进入或占领类动作，目标会被判成攻击等其他动作时直接拒绝。装车成功需重新观测载具的 `passengers`；从载具卸下用 `unload`。
- `unload` 让运输载具卸下载员，发起方是载具本身；`scatter` 是散开，两者都不需要目标。
- `guard` 对应界面上的警戒指令，下发的是原生 `Area_Guard(11)` 而不是 `Guard(5)`：前者的处理函数对采矿单位会重新排入采矿任务，对防守单位也会主动扫描目标。下发后单位原地警戒，不需要目标。
- 让采矿单位去某格采矿用 `move` 或 `attack_move` 都可以：到达时脚下有矿就自动进入 `HARVEST(10)`，与下发的是哪个移动任务无关；两者差别只在途中遇敌是否交战。
- 采矿单位的任务值可判断它在做什么：`10` 采矿、`7` 进入矿场、`16` 卸货、`5` 已脱离采矿。正常循环不会出现 `5`，出现它表示被打断、找不到矿或路被堵。
- `stop` 下发原生空闲事件，与界面停止指令同源；它是任务层面的停止，不保证正在进行的部署或进入动作立即中断。
- 引擎拒绝整条命令（action、目标、目的地）时会返回失败，命令因此报错而不是伪装成已受理；被逐项跳过的源单位通过 `skipped` 报告。

## 会话分组

三个工具把一组单位编号存成一个名字，之后三组单位命令用 `group` 代替 `unit_ids`（两者只能给一个）：`set_group(*, name, unit_ids)` 命名或替换，`query_groups()` 列出全部分组与成员状态，`clear_group(*, name)` 只忘掉名字，不改变单位当前任务。

分组只存在于当前会话，进程重启或换局即失效；它不是引擎里的编队状态，也不提供队形。原版没有队形机制，多单位命令仍指向同一格，需要保持相对位置时由调用方拆成多条指令。

分组在每次下令时重新核对成员，成员状态有三种：`active` 现在可以接受命令；`unobserved` 编号仍然保留但当前不可见，例如单位正待在运输载具或建筑内；`gone` 编号已不存在。`unobserved` 的成员不会被剔除，下车后会重新变为 `active`；订单回执里的 `skipped` 列出本次被跳过的成员及其状态。整个分组都不可用时命令报错而不下发。


## 建筑命令

### `sell_buildings(*, building_ids)`

出售本机当前观测到的建筑，返回 `action`、`building_ids`、`submitted`。`building_ids` 来自 `query_buildings`，形状、可见性、在地图上与本机归属的校验同单位命令；引擎决定每座建筑能否出售，哪些建筑可卖是静态规则，不在字段中表达。扣款、退款和建筑消失都在回执之后发生，需要另行观测确认。

### `redeploy_building(*, building_id, x, y)`

把一座已展开的建筑回收成单位并派往目标格，等价于选中它再点空地。只有能展开成单位的建筑（例如建造厂）可以这样做，其他建筑会被引擎拒绝。回收由引擎排入事件队列，新的单位要在随后几帧才出现，需要重新观测再下命令。

这一步依赖游戏的「MCV 可回收」选项，本运行时在 `spawn.ini` 里固定开启（`MCVRedeploy=True`）；关闭时命令会返回引擎拒绝。

### `set_building_repair(*, building_ids, on)`

设置本机建筑的维修目标状态，`on` 必须是布尔值，返回 `on`、`building_ids`、`submitted`。离线/单人对局使用原生显式维修开关；多人对局通过同步 `REPAIR` toggle 事件实现，不会直接写本地维修位。多人模式下，引擎按当前维修位和队列中同目标 toggle 的奇偶性决定是否入队，因此重复提交相同目标状态不会反转；建筑必须唯一、在地图上且归本机所有，`building_ids` 的其余校验同 `sell_buildings`。`submitted=true` 表示游戏循环已接受命令/事件，不代表维修或扣款已完成；需后续观测 `being_repaired`、生命值和资金。维修扣款和资金不足时引擎如何停修不由本接口建模；`being_repaired` 只表示引擎当前维修位，不是玩家开关，也不解释停止原因；`production_out_of_funds` 是工厂产线事件，不能用来推断建筑维修。需要检测“维修是否卡住”的学习 Action 应自行采样 `being_repaired`、生命值和资金。建筑满血后维修会自行结束。若发送后连接中断或回执未知，不要盲目重发 toggle；先重新读取状态再判断。

### `set_primary_factory(*, building_id)`

把一栋本机建筑设为它所在产线的主工厂，返回 `building_id`、`submitted` 和 `changed`。已经是指定产线主工厂的建筑不会重复切换（`changed=false`，不发送引擎事件）；该命令只设置、不取消。**不需要也不能指定产线**：引擎按建筑类型自行推断，并决定这栋建筑能否成为主工厂，不能时命令直接报错。新造的单位从主工厂出发，因此这项设置会影响后续生产的位置，而不是修改已有单位。

设置后产线归属会跟着变化。`get_production_state` 的 `line` 是从主工厂指针反推的，切换后某条线的在产物品可能表现为「消失」而不是「搬家」；确认方法是重新查询 `is_primary_factory` 与产线状态，不要只凭一次读数下结论。

### `set_rally_point(*, building_id, x, y)`

移动一座本机工厂的集结点，返回 `building_id`、`cell`、`submitted`。`x`、`y` 是地图格索引；发起方必须是当前可见、在地图上、属于本机的建筑，且地图格在范围内。

引擎把集结点写进 `TechnoClass::Focus`（通过异步 ARCHIVE 事件），`query_buildings` 的 `rally_point` 可以回读：本机建筑返回 `{"x", "y"}`，非本机或没有 Cell focus 时为 `null`。回读可能滞后一帧；`null` 表示未知，不等于没有集结点（工厂会自动补默认集结点）。同一座建筑可以反复设置，后一次覆盖前一次。

### `unload_building(*, building_id)`

让一座本机建筑释放它的驻军，返回 `building_id`、`submitted`。发起方是**建筑**而不是单位，所以单独成方法；卸运输载具用 `order_units(action="unload")`。

建筑必须在当前可见、在地图上、属于本机。撤出之后 `query_buildings` 的 `garrison.current` 会下降，这是确认结果的方式。

### `launch_superweapon(*, superweapon, x, y)`

对一格地图目标派发当前玩家的超级武器或支援技能，返回 `superweapon`、`cell`、`submitted`、`dispatched`。类型 3、4 的超时空两阶段不能通过此方法单独派发，必须用下面的 `launch_chronosphere`。

`superweapon` 是类型序号 0–11，取自 `get_game_info` 的当前玩家 `players[].superweapons`。Python 层核对玩家持有该类型；引擎层还会验证当前玩家是本机存活人类、已授予、未挂起，并通过原生 `CanFire` 判定。单人对局直接调用原生发射入口；联机对局把 `SPECIAL_PLACE` 网络事件交给引擎，各席位在调度帧执行同一技能，派发时不立即生效。拒绝时命令报错；`submitted` 表示游戏循环已完成命令处理，`dispatched` 在单人表示已调用原生派发入口，在联机表示事件已进入发送队列。原生 `Fire_SW` 的布尔返回值固定为真，不能据此确认就绪、命中或效果成功，因此回执不提供 `launched` 成功标志。

**只能指定格子，不能指定目标物体**：引擎的发射入口只接收格子和技能序号。目标格是否有效、效果是否生效，都要靠后续观察确认。

### `launch_chronosphere(*, source_x, source_y, target_x, target_y)`

在同一个游戏循环命令中，先选择源区域，再派发目标区域。四个参数均为地图格索引；原生层会在第一阶段前核对两处合法坐标、唯一的超时空类型、同一玩家的前后阶段依赖、源超武已授予且可用。隐藏的目标阶段不要求已授予或已充能。单人对局直接执行模拟；联机对局把源阶段与目标阶段依次封装成两条 `SPECIAL_PLACE` 网络事件，在同一调度帧由全席位执行，本地不立即生效。存在未完成的界面超武选择时也会拒绝。

返回 `source`、`target`、`submitted`、`source_activated`、`destination_dispatched`。单人对局下 `source_activated` 表示源坐标和充能转移已得到原生状态确认，`destination_dispatched` 只说明已调用第二阶段；联机对局下两者只表示两条事件已进入发送队列。最终是否传送以及哪些单位被传送，要靠后续位置观测确认。失败、超时可能发生在第一阶段之后，不能自动重发或恢复充能。

超时空的 `superweapon_ready` 事件可能在等待目标选择时再次出现，不代表完成了一轮重新充能；不能用它判断两阶段事务是否已结束。

### `place_beacon(*, cell_x, cell_y)`

在当前玩家的地图格放置一个信标，返回 `slot`、`cell_x`、`cell_y`、`submitted`。仅 `lan` 与 `internet` 会话可用：引擎只在这些模式下把信标广播给其他席位并触发接收方的雷达事件，单人、战役与遭遇战会以 `not_multiplayer` 拒绝，不做本地放置。每名玩家最多 3 个，已满时报 `beacon_limit`；House 编号没有对应信标行时报 `unsupported_house`。

`slot` 是引擎实际填入的槽位（0–2），由原生层在调用前后比对整行得出：原生放置入口没有返回值，并且总是填入第一个空槽。`submitted` 只说明游戏循环已执行该命令，盟友是否已经显示要重新读 `get_player_state().beacons`。信标高度由原生层按地形层数计算，调用方只给地图格。

### `remove_beacon(*, slot=None, cell_x=None, cell_y=None)`

删除本机玩家的一个信标并广播删除，返回 `slot`、`cell_x`、`cell_y`、`submitted`。用 `slot` 或 `cell_x`/`cell_y` 指定，两者互斥；都不给时只在玩家恰好有一个信标时生效，有多个会报 `invalid_arguments` 要求改用 `slot`。按位置指定时该格必须恰好有一个自己的信标，否则报 `target_unavailable`。别人的信标无法删除：引擎只允许删除自己的信标，原生层会在执行前核对槽位归属。

引擎只删除「当前选中」的信标，所以原生层依次执行：清除选中、用该信标的原始坐标做命中测试、确认选中的就是目标、按 `-1/-1` 形式删除、再清除选中。选中被另一名玩家的信标抢走时整条命令报错且不做修改。删除后原生层核对槽位已空。

### `set_beacon_text(*, text, slot=None, cell_x=None, cell_y=None)`

替换本机玩家一个信标的文字并广播给其他席位，返回 `slot`、`cell_x`、`cell_y`、`text`、`submitted`。定位规则与 `remove_beacon` 完全相同，同样只能改自己的信标。

`text` 必须是字符串，按 UTF-16 编码单元计数（代理对算 2 个），上限 127；超出时整条命令报 `invalid_arguments` 而不是截断，空串表示清除文字。NUL、CR、LF 不允许。文字先校验再选中，被拒绝的请求不会改变引擎的选中状态。

`remove_all_beacons` 不在 EnginePort 上：它由 Action 读 `get_player_state().beacons` 后逐个调用 `remove_beacon(slot=...)` 组合而成，返回 `removed` 列表与 `count`，没有自己的信标时返回空结果。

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

## Action 管理

`EnginePort.actions` 是每席位 Action 宿主，可能为 `None`。宿主接口：

- `list(*, include_finished=False)`：实例列表；
- `get(instance)`：单个实例；
- `stop(instance)`：取消实例并级联子实例，幂等；
- `start(action_id, payload=None)`：启动实例并立即返回。

Action 内使用 `ctx.actions`，其 `start` 会自动把当前实例记为父实例。实例结果只保留可序列化摘要；运行中实例始终可见，已结束实例有保留上限。
