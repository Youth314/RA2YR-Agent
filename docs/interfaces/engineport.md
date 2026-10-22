# EnginePort 只读观测接口

`ra2yr_agent.engine_port.EnginePort` 是可信 Python 代码可引用的入口；RA2YRCpp 命令、HTTP 与 protobuf 细节留在 `engine` 实现层。服务只向本机 `127.0.0.1` 默认端口 `14521` 发送二进制 protobuf HTTP 请求，不提供游戏控制操作。

## 运行前提

先按[游戏侧运行环境](../game-runtime.md)构建并准备游戏副本，再从仓库根目录运行 `python3 scripts/run_mcp.py` 启动 stdio MCP 服务。也可以直接设置 `PYTHONPATH=src` 并运行 `python3 -m ra2yr_agent.mcp.server`。`RA2YR_HOST`、`RA2YR_PORT` 和 `RA2YR_TIMEOUT` 可覆盖连接参数；主机必须是 loopback 地址。默认 protobuf 模块来自 `build/game-runtime/engine/src/protocol`，自定义构建目录用 `RA2YR_PROTOCOL_PATH` 指定。

## 可读当前状态

`get_current_state(limit=200)` 主动读取状态、更新共享对象池并返回普通字典。`limit` 为 1–1000 的整数，只分别限制响应中的单位列表和建筑列表，不限制对象池本次更新的范围；结果用 `truncated.units`、`truncated.buildings` 明确标注是否还有符合条件的对象未返回，不把截断列表当作总兵力统计。

```python
from ra2yr_agent.engine_port import EnginePort, GameStage, Mission

state = EnginePort().get_current_state()
if state["stage"] == GameStage.IN_GAME:
    money = state["player"]["money"]
    for unit in state["units"]:
        if unit["is_owned"] and unit["mission"] == Mission.MOVE:
            print(unit["type_name"], unit["health"], unit["position"])
```

### 返回内容

| 字段 | 含义与来源 |
| --- | --- |
| `stage`、`frame` | `GameStage` 整型枚举与当前游戏快照帧号 |
| `player.house_id`、`name`、`country_id` | 当前玩家的 House 编号、名字、国家规则标识；空名字或国家为 `None` |
| `player.money` | 当前玩家 `House.money`，上游读取 `HouseClass.Balance`；不混入其他玩家资金 |
| `player.power.output`、`drain` | 当前玩家发电量与耗电量 |
| `player.defeated` | 当前玩家是否失败 |
| `units`、`buildings` | 已探索区域中在地图上且非 limbo 的单位与建筑；不包含运输中等离图对象 |
| 对象的 `id` | 包装层分配的不透明非负整数；单位、建筑共用 ID 空间，不是地址或类型 ID |
| 对象的 `visible`、`observed_frame` | 本次观测是否可见，以及最后一次可见观测的帧号；当前状态响应只含 `visible=True` |
| 对象的 `type_name` | 英文名称；单位保留确认的 Rules `Name` 拼写，缺少类型资料时为 `None` |
| 对象的 `type_name_zh` | 已确认的中文名称；未知名称、未提供翻译的建筑或缺少类型资料时为 `None` |
| `owner_house_id`、`is_owned` | 内部通过对象与 House 地址关联取得所属方，再比较当前玩家；无法关联时均为 `None` |
| `health.current`、`maximum` | 当前生命值与类型 `strength`；类型资料缺失或最大值非正时，最大值为 `None` |
| `position.x/y/z` | 世界坐标，单位为 lepton；每格 256 leptons |
| `position.cell_x/cell_y` | 对应格坐标，世界坐标除以 256 并向零截断 |
| 单位的 `mission` | `Mission` 整型枚举，未知任务值为 `None`，不是命令成功状态 |
| 单位的 `veterancy` | 预留的 `Veterancy` 整型枚举字段；当前 proto 无经验/等级，固定为 `None` |
| 建筑的 `garrison.current`、`maximum` | 当前驻军与容量；当前 proto 均未提供，固定为 `None`，不能据此判断是否可驻军 |
| `unavailable_fields` | 当前上游未提供的等级与驻军字段列表，避免将未实现误认为零 |
| `observation` | 标注 `visibility="explored_cells"`、`atomic=False` |

`GameStage`、`Mission`、`Veterancy` 从 `ra2yr_agent.engine_port` 导入，均为 `IntEnum`；`Veterancy.RECRUIT=0`、`VETERAN=1`、`ELITE=2` 是包装层语义值，不是对原始经验浮点数的强制转换。尚未接通的字段不伪造枚举值。

### 类型名称与身份

上游类型 `name` 来自 `AbstractTypeClass.Name`，不是 INI `ID`，也不是本地化的 `UIName`。单位的 `type_name` 保留已确认英文拼写，例如 `GI`、`IFV`、`Shock Trooper`、`Desolater`，不自行扩写缩略词或改用其他英文别名；`type_name_zh` 按英文名称精确匹配 73 项常规生产候选的中文表，例如 `GI` → `美国大兵`、`IFV` → `多功能步兵战车`、`Shock Trooper` → `磁爆步兵`。运行时翻译数据位于 [unit_names.py](../../src/ra2yr_agent/engine/unit_names.py)。未收录的非空英文名原样保留，中文为 `None`，不猜测 mod 名称，也不把 `E1`、`FV` 等 ID 当作已返回的类型标识。中文名称可能重复，例如两种不同英文名称均译为 `装甲运兵船`，不能通过中文反推唯一单位类型。建筑保留已实现的英文别名转换，普通建筑的中文名尚未接入。

已确认的平民步兵描述归并为 `Civilian`；建筑描述 `Building`、`ZZZ Building` 归并为 `Civilian Building`。名称归并有对象类别限制，不按 `CIV`、`CA` 前缀猜测；科技建筑、可占领设施和特殊武装建筑不因环境名称归并而丢失区别。归并只是显示，不决定所属方、可操作性或驻军能力；这两种通用名称分别附带中文 `平民`、`民用建筑`。当前不提供兵种分类或中文到唯一类型的反向解析。

类型资料通常只出现在首帧，当前状态中缺少时仅读取 `ReadValue.initial_game_state` 的类型目录，检查初始帧不晚于当前帧且 House 地址/编号集合一致后内部关联；不暴露初始对象情报，也不缓存跨局地址。此检查不能证明多次读取原子一致，切局瞬间仍可能出现未知字段。上游未导出可靠的原始类型 ID，不能从名称反推。返回行的 `id` 是包装层观测身份，限制与生命周期见下文；当前没有操作命令，也不能把 ID 当作地址直接提交给底层。

### 读取边界

未进入游戏时只返回阶段、帧号、空列表及 `player=None`，不读取地图或返回陈旧对象。游戏中地图未准备好、当前玩家不唯一时明确报错，不退回无裁剪状态。未知阶段明确报错。常规入口只使用 `ReadValue`，不调用可能解除暂停的直接 `GetGameState`。

游戏状态、地图、必要时初始类型目录分别读取，`frame` 只代表游戏状态读取，不是地图的共同帧号。不保证原子快照，也没有严格的同游戏帧网络合并。可见性采用下述已探索区域规则，不代表逐玩家视线、隐形/伪装检测；`is_owned` 也不构成操作授权。

## 对象池单位查询

```python
engine = EnginePort()
engine.get_current_state(limit=1)  # 主动刷新整个池；这里只限制状态响应大小

own_units = engine.query_units(owner="self")
infantry = engine.query_units(type_name="GI", fields=["type_name_zh", "health"])
remembered = engine.query_units(visible=False, fields=["position"])

if own_units["units"]:
    unit_id = own_units["units"][0]["id"]
    one_unit = engine.query_units(id=unit_id)
```

这些 Python 查询复用同一次刷新，不再访问游戏。未初始化或上次刷新失败时，首次有效查询会主动刷新；之后需要新信息时再次调用 `get_current_state()`。原始兼容读取不更新对象池。接口按顺序调用使用，不提供跨线程同步或自动刷新。

签名为 `query_units(*, id=None, type_name=None, owner=None, visible=True, fields=None)`，只接受以下五个参数，全部筛选条件取交集：

| 参数 | 含义 |
| --- | --- |
| `id` | 精确匹配一个对象 ID；不指定则不过滤，过期或不匹配返回空列表 |
| `type_name` | 精确匹配英文名称，如 `GI`、`IFV`；不接受类别整数或 INI ID |
| `owner` | `"self"` 为当前玩家，非负整数为指定 House 编号，`None` 不过滤；不能把“非己方”自动解释为敌方 |
| `visible` | `True` 仅本次可见，`False` 仅池中历史不可见记录，`None` 包括两者 |
| `fields` | 选择顶层字段；`None` 返回所有单位字段，空序列返回身份字段；不支持嵌套路径或任意表达式 |

结果仍是字典：`{"frame": ..., "current_player_house_id": ..., "units": [...], "returned": ...}`。单位字段与当前状态中的单位一致，不含建筑。投影始终保留 `id`、`visible`、`observed_frame`，避免把历史记录误作实时状态；选择 `health`、`position` 时返回整个对应字典。可选字段见上表，单位另含 `mission`、`veterancy`，不提供 `garrison`。查询没有 `limit`、`filters` 或 `owner_id` 参数，也不静默截断结果；最多返回固定池容量内的记录。

### 历史记录与 ID 生命周期

每个 `EnginePort` 拥有一个固定 65,536 槽位的字典对象池，单位和建筑共用。首次可见才分配 ID，未见过的隐藏对象不会进入公开登记。存储槽位用最小堆复用，公开 ID 则独立单调递增，不因槽位复用或池重置而重新分配旧值。返回字典及嵌套数据均为副本，调用者修改结果不会改变池。ID 仅在该 `EnginePort` 实例中有效，不保证不同实例或进程重启后的全局唯一。

完整原始对象列表用于内部存活跟踪，不以离图、运输中或不再可见推断销毁。历史对象失去可见性后，名称、所属方、血量、位置和任务全部冻结在最后可见帧；隐藏对象的捕获、移动、受损等实时变化不会更新公开字典。历史筛选同样使用最后可见的所属方和类型，而不是隐藏的当前值。

原始对象消失后，内部槽位标记为可回收，历史字典可保留到槽位被复用；`visible=False` 不是仍存活的承诺，既可能是失去视野，也可能是离图或已经消失。历史记录消失也不单独构成销毁通知。所有槽位均被存活登记占用时，新对象登记明确报容量耗尽，不部分提交刷新，也不静默淘汰仍存活记录。

离开对局、观测到帧号倒退、当前玩家或 House 地址/编号集合变化时清空池，旧 ID 失效。此机制不能识别两次观测间所有快速切局/读档，也不能可靠识别地址在两次观测间被销毁后复用的情况；地址持续匹配时保留 ID，不声称拥有游戏引擎级的生命周期唯一性。刷新读取失败时不再把旧池作为当前可用状态，后续查询会重试刷新而不是静默使用旧值。

## 原始兼容 Python API

- `get_system_state()` 调用 `GetSystemState` 并保留返回字段；RA2YRCpp 当前可能不填写声明的连接 host/port 与队列 size，连接列表也可能因服务端异步填充而不完整。
- `get_game_state()` 用 `ReadValue.game_state` 读取当前快照，避免 `GetGameState` 在 single-step 配置下解除暂停的副作用。
- `get_game_state_endpoint()` 调用上游 `GetGameState` 原命令；仅在明确接受该 single-step 副作用时使用。
- `read_value(field)` 支持 `game_state`、`map_data`、`initial_game_state`、`event_buffer`、`map_data_soa`、`load_state` 六个上游分支；每个请求只选择一个分支。

公开 protobuf 视图保持上游字段名与非指针值，但隐藏字段名为 `pointer_*` 的运行时地址，以及 `House.self`、`Factory.owner/object/queued_objects` 等被上游声明为非指针名的地址字段。可读查询只使用 `House.array_index` 作为 `owner_house_id`；`House.faction` 不是所属方标识。

## MCP 工具与限制

stdio MCP 服务注册 `get_current_state` 和 `query_units` 工具。前者仅接受可选 `limit`，调用同名 Python 入口；后者接受上述五个查询参数，每次有效工具调用先主动刷新整个池，再在本地筛选，不会永久复用旧观测。Python 代码可以一次刷新后多次本地查询，MCP 的独立调用则不承诺同帧只通信一次。两者将枚举序列化为 `{"value": 2, "name": "MOVE"}` 这样的值/名称组合，并提供文本 JSON 及同内容的 `structuredContent`。原始状态读取留给可信 Python 使用，不通过 MCP 返回 protobuf 转储或运行时地址。兼容原始视图只隐藏地址，不等同于已做视野过滤的可读状态。连接或数据准备失败返回工具错误，不伪装成空对局。启动方式见运行前提。

[scripts/smoke_observation.py](../../scripts/smoke_observation.py) 可在 RA2YRCpp 服务运行时读取 `GetSystemState`、六个 `ReadValue` 分支及可读状态并输出摘要；它不会调用可能解除 single-step 暂停的直接 `GetGameState`，也不会打印完整状态。

可见性规则以 RA2YRCpp `MapData.cells[].shrouded` 为准；尚未验证 Rift Generator 引起的战雾行为。主动刷新后未进入对局时返回空池；缺少地图数据或无法解析当前玩家所属方时明确报错，不返回未裁剪对象。只读接口不发出游戏命令；其观测结果仍受 RA2YRCpp 快照更新节奏影响。
