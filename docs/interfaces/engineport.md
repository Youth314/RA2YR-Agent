# EnginePort 游戏接口

`ra2yr_agent.engine_port.EnginePort` 为可信 Python 代码提供可读字典；RA2YRCpp 命令、HTTP、protobuf 和地址关联留在内部实现。它提供状态刷新、对局信息、己方玩家状态、单位查询、建筑查询、可建造类型查询，以及只操作本机玩家自身对象的生产、放置与单位命令，还有一个供 Action 使用、不注册为模型工具的事件发射器。Action 通过这些公开方法与游戏交互，不直接使用内部协议客户端。

## 运行前提

先按[游戏侧运行环境](../game-runtime.md)构建并准备游戏副本，再从仓库根目录运行 `python3 scripts/run_mcp.py` 启动 stdio MCP 服务；也可设置 `PYTHONPATH=src` 并运行 `python3 -m ra2yr_agent.mcp.server`。服务默认向本机 `127.0.0.1:14521` 发送二进制 protobuf HTTP 请求。`RA2YR_HOST`、`RA2YR_PORT`、`RA2YR_TIMEOUT` 可覆盖连接参数；主机必须是 loopback 地址。默认生成绑定来自 `build/game-runtime/engine/src/protocol`，`RA2YR_PROTOCOL_PATH` 可指定包含绑定的其他目录。

## Python 使用方式

```python
from ra2yr_agent.engine_port import EnginePort, GameStage, Mission

engine = EnginePort()
info = engine.get_game_info()  # 查询自动先检查并刷新当前帧
for player in info["players"]:
    print(player["name"], player["country_id"], player["alive"])

own = engine.get_player_state()
if own["stage"] == GameStage.IN_GAME:
    print(own["player"]["money"], own["player"]["power"])
    units = engine.query_units(owner="self", fields=["type_name_zh", "mission", "health"])
    buildings = engine.query_buildings(owner="self", fields=["type_name", "garrison"])
    options = engine.list_buildable(kind="building")
    for unit in units["units"]:
        if unit["mission"] == Mission.MOVE:
            print(unit["id"], unit["type_name_zh"], "正在移动")
```

观测与命令接口顺序调用，不提供跨线程同步。事件接收使用独立后台线程，不更新观测缓存；订阅回调应快速返回，不在回调中并发调用观测或命令接口。各次查询可能跨游戏帧，需检查返回的 `frame`，不能把连续调用当作原子事务。返回字典及嵌套内容均为副本，调用方修改不会改变缓存或池。

## 连接生命周期

MCP 服务的生命周期与游戏进程相互独立：游戏可以被关闭、重启或替换。异步命令需要保持打开的连接，因此 `EnginePort` 把它们交给一层独立的连接管理，而不是把「上一次命令结果未知」永久记录在实例上。

- 命令通道在首次需要时自动建立；`attach_game()` 可以显式重建，返回 `instance_id`、`previous_instance_id` 与 `restarted`。
- 服务实例标识由游戏侧 `GetSystemState` 的 `instance_id` 提供，每次游戏进程启动都会变化。`restarted=true` 时本实例的观测缓存、对象池与玩家信息会被清空，需要重新查询。
- 一次提交如果没拿到匹配回执，错误会说明「结果未知、不要自动重放」，并且这条 socket 会被退役；下一次命令使用新建的连接，不会因为上一条未知的命令永久失效。
- 连接失败发生在提交之前时不退役连接，游戏随后启动仍可在同一通道上成功。
- 退役不等于上一条命令没执行。重连后用查询对账，不要盲目重发。

```python
attach = engine.attach_game()      # {"instance_id": ..., "restarted": True, "attached": True}
if attach["restarted"]:
    engine.query_units()           # 上一个实例的缓存已被丢弃
```

## 刷新与同帧复用

`refresh_state(*, force=False)` 返回 `{"stage": GameStage.IN_GAME, "frame": 1234, "refreshed": True}` 这样的摘要，不包含玩家资金或对象列表。`refreshed=True` 表示本次完成了整轮缓存/对象池刷新；`False` 表示复用此前成功刷新过的同帧观测。

每个有效查询都先调用该方法。当前协议没有帧号专用入口，每次仍须读取 `ReadValue.game_state`，才能比较阶段、帧号和 House 地址/编号/当前玩家签名。键未变化且上次完整刷新成功时，不再读取地图或初始类型目录，也不重新转换字段或更新对象池；不能将此机制理解成同帧零通信，游戏状态本身仍会传输。

新帧或签名变化时完整读取所需地图和类型目录，并刷新全体当前可见对象，不按响应数量裁剪。`refresh_state(force=True)` 可在同帧强制重读，适用于需要重试同帧补齐的数据。默认命中缓存时，同帧内改变的资金、可见性或对象字段不会再次更新；首次刷新时地图/身份未准备好会报错，后续同帧调用重试，而不是把失败当作已完成刷新。任何读取或转换失败都会使缓存失去可用状态，不静默返回陈旧结果。

未进入对局时，刷新清空对象池，信息查询保留阶段与帧号，玩家名单为空，己方状态 `player=None`。未知阶段明确报错。只使用 `ReadValue`，不调用可能解除 single-step 暂停的直接 `GetGameState`。

游戏状态、地图和必要时初始类型目录是分别读取的，不保证共同帧号；返回 `frame` 代表游戏状态采样帧。观测仍受上游解析间隔影响。

## 对局与全局玩家信息

`get_game_info()` 返回 `{"stage": ..., "frame": ..., "players": [...], "unavailable_fields": [...]}`，不夹带单位、建筑或己方经济数据。

| 玩家字段 | 含义 |
| --- | --- |
| `house_id` | House 的 `array_index`，用于所属方筛选 |
| `name` | 玩家名字，空值为 `None` |
| `country_id` | 国家规则标识，例如 `Americans`；空值为 `None`，不是所属方编号 |
| `alive`、`defeated` | `alive` 是 `not House.defeated`，表示尚未判负，不代表仍有单位存活 |
| `current_player` | 是否为本端控制的当前玩家 |
| `start_position` | 出生位置编号，当前协议未提供，为 `None` |
| `start_cell` | 出生格坐标，当前协议未提供，为 `None` |
| `color`、`team` | 颜色和队伍，当前协议未提供，均为 `None` |

`unavailable_fields` 明确列出以上未接通的出生位置、颜色和队伍字段。不通过建筑或单位当前位置猜测出生点。当前名单覆盖协议返回的全部 House，可能包含 Neutral/Special 等中立或特殊 House，不能据此直接统计实际参赛人数；尚未接入可靠的参赛席位分类。地图信息和开局规则尚不在当前返回范围。

名单不包含其他玩家的资金、电力、生产队列等私有情报。

## 己方玩家状态

`get_player_state()` 返回 `{"stage": ..., "frame": ..., "player": {...}}`，只面向当前玩家，不接受其他玩家 ID。

| `player` 字段 | 含义 |
| --- | --- |
| `house_id`、`name`、`country_id` | 当前玩家的 House 编号、名字、国家规则标识 |
| `money` | 当前玩家 `House.money`，上游读取 `HouseClass.Balance` |
| `power.output`、`power.drain` | 发电量与耗电量 |
| `defeated` | 是否已经判负 |

未进入游戏时 `player=None`，不是通信失败；通信或数据准备失败明确报错。生产队列尚未接入。

## 单位与建筑查询

`query_units(*, id=None, type_name=None, owner=None, visible=True, fields=None)` 和 `query_buildings(...)` 参数相同，各自只查询对应对象，且全部条件取交集：

| 参数 | 含义 |
| --- | --- |
| `id` | 精确匹配包装层分配的非负整数 ID；过期或不匹配返回空列表 |
| `type_name` | 精确匹配英文名称，如 `GI`、`IFV`；不接受类别整数或 INI ID |
| `owner` | `"self"` 为己方，非负整数为指定 House 编号，`None` 不过滤；非己方不等于敌方 |
| `visible` | `True` 仅本次观测可见，`False` 仅历史不可见记录，`None` 两者都包括 |
| `fields` | 选择顶层字段；`None` 返回默认精简集，`["*"]` 返回全部，显式列出时额外补 `id`、`visible`、`observed_frame`；不支持嵌套路径或表达式 |

结果为 `{"frame": ..., "current_player_house_id": ..., "units": [...], "returned": ...}`；建筑查询把 `units` 换成 `buildings`。默认精简集是 `id`、`type_name`、`type_name_zh`、`is_mine`、`health`、`position`，建筑再加 `garrison`；需要归属编号、任务、等级或可见性时显式列出，或用 `["*"]` 取全部。选择 `health`、`position`、`garrison` 时返回对应整个字典。没有 `limit`、`filters` 或 `owner_id` 参数，不静默截断；容量耗尽明确报错。

### 对象字段

| 字段 | 含义 |
| --- | --- |
| `id` | 不透明的观测身份，单位、建筑共用编号，不是内存地址或兵种 ID |
| `visible`、`observed_frame` | 本次刷新是否可见，以及最后可见观测帧 |
| `type_name`、`type_name_zh` | 英文名与已确认中文名；缺少名称/翻译时对应字段为 `None` |
| `owner_house_id`、`is_mine` | 所属 House 编号与是否属于本机玩家；`is_mine` 由前两者推导，不能关联时为 `None` |
| `health.current`、`health.maximum` | 当前生命值、类型 `strength`；最大值缺失或非正时为 `None` |
| `position.x/y/z` | 世界坐标，单位 lepton，每格 256 leptons |
| `position.cell_x/cell_y` | 世界坐标除以 256 并向零截断得到的格坐标 |
| 单位的 `mission` | `Mission` 整型枚举，未知值为 `None`，不是命令执行结果 |
| 单位的 `veterancy` | 引擎 `TechnoClass::Veterancy` 折算的等级；`0`/`1`/`2` 对应新兵/老兵/精英，未知为 `None` |
| 建筑的 `garrison.current`、`garrison.maximum` | `BuildingClass::Occupants` 数量与 `BuildingTypeClass::MaxNumberOccupants`；未知为 `None`，`maximum` 为 0 表示该类型不可驻军 |

建筑不包含 `mission`、`veterancy`，单位不包含 `garrison`；投影这些不适用字段会报错。`GameStage`、`Mission`、`Veterancy` 从 `ra2yr_agent.engine_port` 导入，均为 `IntEnum`；`Veterancy.RECRUIT=0`、`VETERAN=1`、`ELITE=2` 是包装层语义值，不是对原始经验值的强制转换。

### 名称与可见性

上游 `ObjectTypeClass.name` 来自 `AbstractTypeClass.Name`，不是 INI `ID` 或本地化 `UIName`。单位保留已确认英文拼写，例如 `GI`、`IFV`、`Shock Trooper`、`Desolater`，不自行扩写或改用别名；[unit_names.py](../../src/ra2yr_agent/engine/unit_names.py) 维护 73 项英文名到中文名的映射。未收录英文原样保留、中文为 `None`；中文可能重复，不能据此反推唯一类型。建筑仅有部分英文规范化，普通建筑中文表未接入。当前无兵种语义分类。

确认的平民步兵描述归并为 `Civilian`／`平民`，建筑 `Building`、`ZZZ Building` 归并为 `Civilian Building`／`民用建筑`。归并有对象类别限制，不按 `CA`、`CIV` 前缀猜测，不决定所属方、驻军能力或可操作性。

可见性采用 `MapData.cells[].shrouded` 表示的已探索格，不是逐玩家即时视线或隐形检测；尚未验证 Rift Generator 行为。只有在地图上、非 limbo、有位置且处于已探索格的对象才更新公开字段。历史不可见对象的名称、所属方、血量、位置、任务冻结在最后可见帧，筛选也使用这些旧值；未见过的隐藏对象不会登记。`is_mine` 是观测字段，不构成操作授权；单位命令会重新检查当前对象身份和归属。

### 对象池与身份生命周期

每个 `EnginePort` 有固定 65,536 槽位的字典池。内部按地址关联，空闲槽位以最小堆复用，公开 ID 独立递增，不因槽位复用或重置而复用旧值。ID 仅在这个实例中有效，不保证跨实例或进程重启全局唯一。

完整原始对象列表用于内部存活跟踪，不以离图、运输中或失去可见性推断销毁。原始对象消失后槽位可回收，但历史字典可保留到被复用；`visible=False` 不承诺仍存活，历史记录消失也不是销毁通知。容量满时不静默淘汰仍存活登记，不部分提交池更新。

离开对局、帧号倒退或 House 地址/编号/当前玩家签名变化时清空池，使旧 ID 失效。不能可靠识别两次采样间发生的地址复用、快速同签名切局或读档，不声称引擎级生命周期唯一性。类型目录缺失时内部读取 `ReadValue.initial_game_state`，核对初始帧和 House 地址/编号集合再关联类型，不暴露初始对象情报；仍不构成原子快照保证。

## 可建造类型

`list_buildable(*, include_unavailable=False, kind=None, line=None)` 返回引擎允许本机玩家现在建造的类型。判定来自 `HouseClass::CanBuild`，不是客户端按前置条件推算，因此与游戏侧边栏一致。

`items` 每项包含 `type_id`（INI 标识符）、`type_name`（英文显示名）、`kind`（`building`/`unit`/`infantry`/`aircraft`）、`line`（生产产线）、`cost`、`tech_level` 和 `available`。默认只返回可建造项；`include_unavailable=True` 会带上"已解锁但当前不可造"的类型（`available=false`）。`kind` 与 `line` 各自可过滤，`buildable` 仍是引擎给出的总数，`returned` 是过滤后的条数。结果按产线的侧边栏顺序排列，同一条产线内按造价与标识符排序。

产线取值与判定：

| `line` | 判定 |
| --- | --- |
| `structures` | 建筑类型且 `BuildCat != Combat` |
| `defense` | 建筑类型且 `BuildCat == Combat` |
| `infantry` | 步兵类型 |
| `vehicles` | 单位类型且 `Naval == false` |
| `naval` | 单位类型且 `Naval == true` |
| `aircraft` | 飞行器类型 |

**不同产线并行推进，同一条产线内串行排队。** 建筑与防御虽然都由建造厂完成，但两条产线可以同时推进；战车工厂、空军指挥部、船坞之间同样并行。`kind` 不能用来判断并行性：`kind="building"` 把建筑与防御合并，`kind="unit"` 把载具与海军合并。侧边栏 `SidebarClass::Tabs[4]` 只是显示分组，同一栏位内可以有多条产线同时推进。

该产线划分依据引擎类型字段（`BuildCat`、`Naval`）与游戏内栏位归属核对得出，不是由 `SidebarClass::GetObjectTabIdx` 直接返回。观察侧可在 `game_state.factories` 中看到各工厂的当前产物与进度。

该查询走异步命令，需要保持打开的连接：RA2YRCpp 在一次性 HTTP 请求返回后就销毁该请求的结果队列，因此异步结果必须通过 WebSocket 按 command id 匹配。空轮询只表示命令尚未完成，不会重发；若超时仍无结果，错误信息会提示连接不可再用，调用方不应重试同一条命令。

游戏窗口失焦时主循环暂停，异步命令不会执行，查询会超时。

## 生产与放置

三条命令只操作本机玩家自己的产线和建筑。它们经内部 `RA2YRCppGameCommands` 下发，原始 proto 与引擎地址不出现在公开接口中；类型用 `list_buildable` 返回的 `type_id` 或 `type_name` 指定（不区分大小写）。命令自身的错误以 `ValueError` 抛出，引擎拒绝以 `RA2YRCppError` 抛出。

`get_production_state()` 返回 `{"frame": ..., "lines": [...]}`，固定六条产线按侧边栏顺序排列，每条包含 `line`、`has_factory`、`current`、`queue`、`ready_to_place`、`on_hold`、`paused`。`current` 是 `{"type_id", "type_name", "progress", "total"}` 或 `null`；`queue` 保留引擎顺序，连续相同类型合并为 `count`；`ready_to_place` 表示建筑已完工、等待放置；`on_hold` 表示引擎因资金不足自动暂停；`paused` 表示玩家通过 `control_production` 暂停了在产物品。

引擎在物品完工待放置、以及产线空闲时也会挂起工厂，因此 `paused` 只在"有在产物品、尚未完工、工厂处于挂起"时为真；完工待放置由 `ready_to_place` 表示。

产线归属不是从在产物品反推的：状态解析在 C++ 侧用 `HouseClass::Primary_For*` 六个指针标注每条工厂。工厂对象按需创建，产线空闲后由引擎移除，因此 `has_factory` 表示该产线此刻是否有活动工厂；没有活动工厂时 `current` 为 `null`。

`produce(*, type, count=1)` 提交生产请求，返回 `line`、`type_id`、`type_name`、`requested`、`confirmed`、`cost_each`。`confirmed` 是引擎实际接受的条数，资金不足时可能小于 `requested`。单位在一条产线内排队：`count` 个请求依次进入引擎队列，一个产线同时只推进一个物品。建筑一次只能造一个，`count` 必须为 1；产线已有在产物时再次下单会被拒绝，而不是替换正在建造的建筑。`count` 上限 64。

`place_building(*, type, x=None, y=None)` 放置已完工的建筑，返回 `type_id`、`type_name`、`cell`、`position`、`placed`。省略坐标时以本机玩家建筑的中心为锚点向外搜索，由引擎的 `PlaceQuery` 判定合法格并取最近的一个；给出 `x`、`y` 时按地图格索引放置，该格不合法则报错。`placed` 表示引擎是否已把完工对象从工厂释放，超时未释放返回 `false`。

`control_production(*, action, line, type=None, count=1)` 控制单条产线：`suspend` 与 `resume` 暂停和继续当前物品，`cancel_current` 放弃正在建造的物品，`remove_queued` 从队列移除 `count` 个指定类型。返回该产线的最新状态并附带 `changed`。`cancel_current` 要求该产线确实在产，取消后队列中的下一件继续生产；被取消的物品不再计费，退款由引擎处理。`remove_queued` 只作用于队列，已在生产的那一件要用 `cancel_current`；队列里没有该类型时 `changed` 为 `false`。

这些命令直接驱动玩家的工厂，不经过其他 House 的产线；`is_mine` 与可见性不构成操作授权。

## 单位命令

按目标参数形状提供三组接口，而不是把引擎任务枚举逐个暴露为工具：

| 方法 | `action` | 目标参数 |
| --- | --- | --- |
| `order_units_to_cell(*, unit_ids, action, x, y)` | `move`、`attack_move` | 地图格索引 `x`、`y` |
| `order_units_to_target(*, unit_ids, action, target_id)` | `attack`、`capture`、`repair` | 当前观测到的单位或建筑 ID |
| `order_units(*, unit_ids, action)` | `stop`、`deploy` | 无 |

`unit_ids` 是 `query_units` 返回的非空、无重复 ID 列表；目标 ID 来自单位或建筑查询。源必须是本机玩家当前可见、存活且在地图上的单位，不能用建筑或历史记录作为源。命令在下发前强制刷新，即使帧号未变也重新核对身份；所有 ID 在本次请求全部解析成功后才发送。目标不可用或历史不可见时拒绝，不用隐藏的实时坐标补齐目标。坐标必须是非负整数且在地图边界内，实际寻路、可通行性、单位能力与目标效果交由引擎处理。

```python
engine.order_units_to_cell(unit_ids=[2, 3], action="move", x=40, y=65)
engine.order_units_to_target(unit_ids=[2, 3], action="attack", target_id=18)
engine.order_units(unit_ids=[2, 3], action="stop")
```

三组返回同形状回执，例如 `{"action": "move", "unit_ids": [2, 3], "submitted": true}`。`submitted=true` 只在 RA2YRCpp 游戏循环完成下令处理、返回匹配 command id 的类型化回执后给出；本地 socket 写入、排队 ACK 都不足以宣告提交。它不保证引擎接受动作，也不代表到达、击毁或部署成功。部署的具体效果取决于单位，不能把它理解成所有单位都能展开基地。

`capture` 与 `repair` 保留不同的操作意图，但都走工程师进入建筑的 `Mission_Capture`；实际维修或占领由引擎根据目标决定，不在 Python 中维护所属方或兵种能力规则。两者对己方受损建筑均已实测为恢复血量并消耗工程师；不要把 `repair` 当成建筑维修扳手、维修车或任意单位的通用维修命令。

命令采用 fire-and-forget：不建立任务对象、不等待任务完成、不设置任务失败条件、不自动重试。模型通过后续查询自行观察位置、任务和血量。连接中断、回执缺失或超时可能发生在下令之后，报提交结果未知，不能当成确定未执行。批量下令不提供回滚事务保证；游戏侧执行中断时错误会说明可能部分提交，禁止自动重发整批。

## 事件发送

`emit_event(*, event, data=None, interrupt=False, frame=None)` 是**给 Action 用的纯发射器**：把 Action 给出的一个事件交给订阅者，不做任何判断。它不注册为 MCP 工具——模型已经在执行中，自己发事件唤醒自己没有意义；谁该在什么时刻发，是 Action 的设计问题。

- 不观察对局、不比对帧、不推断"什么发生了"，也不定义事件名字的含义；名字与 `data` 都是 Action 的约定。
- 不保留历史，也不重放。订阅者当时不在，就收不到；没有订阅者时调用本身仍然成功。
- 不刷新状态。传入 `frame` 时使用事件源提供的无符号 64 位帧号，不改变观测缓存；省略时使用上次观测到的帧号，`0` 表示尚未观测或控制通知没有游戏帧。
- `event` 必须是非空字符串且不超过 64 字符；`data` 必须是对象或 `null`，且可 JSON 序列化；`interrupt` 必须是布尔值。信封按值复制，调用方修改入参或接收方修改副本都不影响其他订阅者。
- `interrupt` 只是调用方的投递偏好：`true` 表示希望立即送达，`false` 表示可以在合适时机合并送达。服务端只把它写进信封，不做任何调度；怎么响应由宿主决定。

```python
# Action 内
engine.subscribe_events(sink)          # sink(envelope) ，可注册多个
engine.emit_event(event="building_ready", data={"line": "structures"})
# → {"event": "building_ready", "frame": 1234,
#    "data": {"line": "structures"}, "interrupt": false}
```

MCP 服务持有它自己的 `EnginePort` 并订阅一次，因此同一信封会原样写进 `notifications/message`：`level` 为 `info`，`logger` 为 `ra2yr.events`，`data` 即上面的信封。Action 必须使用服务持有的那个实例才能送达客户端；在独立进程里自行 `EnginePort()` 发事件不会有订阅者。服务在 `initialize` 中声明 `logging` 能力，并接受 `logging/setLevel`（接受但不按级别过滤，事件总是发出）。

MCP 收到 `notifications/initialized` 后启动独立的 RA2YRCpp 事件接收器，无需等待模型调用游戏工具；stdin 结束时关闭接收器。事件与响应共用同一输出锁串行写出。MCP 通知不提供确认或历史重放；原始事件流的序号、缺口与重连行为见[通用事件推送](events.md)。

独立 Python 调用方在 `subscribe_events(sink)` 后调用 `start_events()` 启动接收，使用完毕调用 `close()`；启动和关闭均幂等，关闭后的实例不重启接收器。C++ 推送事件使用源帧号，经同一个 `emit_event` 发射；事件接收线程不刷新对象池，也不向游戏连接发送命令。

## MCP 与内部诊断

游戏内工具显式注册后调用同名 EnginePort 公开方法，不会自动暴露所有公开方法；三组单位命令、生产与放置命令会改变当前对局，观测查询不改变对局。进程工具的独立入口见[游戏进程生命周期接口](game-process.md)，逐工具的参数字段与返回示例见 [MCP 工具参考](mcp-tools.md)。结果同时提供文本 JSON 和相同内容的 `structuredContent`，枚举转换为 `{"value": 2, "name": "MOVE"}` 这样的值/名称组合。参数错误、连接或引擎下令处理失败返回工具错误，不伪装成空对局或任务执行失败。

公开 `EnginePort` 不提供原始 proto 读取或原始视图类型。调试读取由内部 `RA2YRCppObservationReader` 承担；[冒烟脚本](../../scripts/smoke_observation.py) 同时检查内部原始入口与拆分后的公开接口，只打印摘要，不调用直接 `GetGameState`，不下达命令或启停游戏。
