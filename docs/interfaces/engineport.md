# EnginePort 只读观测接口

`ra2yr_agent.engine_port.EnginePort` 是可信 Python 代码可引用的入口；RA2YRCpp 命令、HTTP 与 protobuf 细节留在 `engine` 实现层。服务只向本机 `127.0.0.1` 默认端口 `14521` 发送二进制 protobuf HTTP 请求，不提供游戏控制操作。

## 运行前提

先按[游戏侧运行环境](../game-runtime.md)构建并准备游戏副本，再从仓库根目录运行 `python3 scripts/run_mcp.py` 启动 stdio MCP 服务。也可以直接设置 `PYTHONPATH=src` 并运行 `python3 -m ra2yr_agent.mcp.server`。`RA2YR_HOST`、`RA2YR_PORT` 和 `RA2YR_TIMEOUT` 可覆盖连接参数；主机必须是 loopback 地址。默认 protobuf 模块来自 `build/game-runtime/engine/src/protocol`，自定义构建目录用 `RA2YR_PROTOCOL_PATH` 指定。

## 可读当前状态

`get_current_state(limit=200)` 返回普通字典，是读取可读状态的入口。`limit` 为 1–1000 的整数，分别限制单位列表和建筑列表；结果用 `truncated.units`、`truncated.buildings` 明确标注是否还有符合条件的对象未返回，不把截断列表当作总兵力统计。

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

类型资料通常只出现在首帧，当前状态中缺少时仅读取 `ReadValue.initial_game_state` 的类型目录，检查初始帧不晚于当前帧且 House 地址/编号集合一致后内部关联；不暴露初始对象情报，也不缓存跨局地址。此检查不能证明多次读取原子一致，切局瞬间仍可能出现未知字段。上游未导出可靠的原始类型 ID，不能从名称反推；返回行也没有稳定实例 ID，不能直接作为未来操作命令的对象句柄。

### 读取边界

未进入游戏时只返回阶段、帧号、空列表及 `player=None`，不读取地图或返回陈旧对象。游戏中地图未准备好、当前玩家不唯一时明确报错，不退回无裁剪状态。未知阶段明确报错。常规入口只使用 `ReadValue`，不调用可能解除暂停的直接 `GetGameState`。

游戏状态、地图、必要时初始类型目录分别读取，`frame` 只代表游戏状态读取，不是地图的共同帧号。没有缓存或查询合并，不保证原子快照。可见性采用下述已探索区域规则，不代表逐玩家视线、隐形/伪装检测；`is_owned` 也不构成操作授权。

## 原始兼容 Python API

- `get_system_state()` 调用 `GetSystemState` 并保留返回字段；RA2YRCpp 当前可能不填写声明的连接 host/port 与队列 size，连接列表也可能因服务端异步填充而不完整。
- `get_game_state()` 用 `ReadValue.game_state` 读取当前快照，避免 `GetGameState` 在 single-step 配置下解除暂停的副作用。
- `get_game_state_endpoint()` 调用上游 `GetGameState` 原命令；仅在明确接受该 single-step 副作用时使用。
- `read_value(field)` 支持 `game_state`、`map_data`、`initial_game_state`、`event_buffer`、`map_data_soa`、`load_state` 六个上游分支；每个请求只选择一个分支。
- `query_units(owner_id=None, filters=(), fields=None, limit=50)` 只查询在已探索单元格中的步兵、车辆和飞机。它先按 `MapData.cells[].shrouded` 裁剪，再按所属方与白名单字段过滤，最后应用结果上限；过滤仅支持 `eq` 和 `in`，最多十项，limit 为 1–200。

公开 protobuf 视图保持上游字段名与非指针值，但隐藏字段名为 `pointer_*` 的运行时地址，以及 `House.self`、`Factory.owner/object/queued_objects` 等被上游声明为非指针名的地址字段。查询结果只使用 `House.array_index` 作为 `owner_id`；`House.faction` 不是所属方标识。

## MCP 工具与限制

stdio MCP 服务注册 `get_current_state` 和兼容的 `query_units` 工具。前者仅接受可选 `limit`，调用同名 Python 入口，枚举序列化为 `{"value": 2, "name": "MOVE"}` 这样的值/名称组合；后者保留原有查询参数和返回格式，其 `type_id` 是对象类别值而非具体兵种 ID。两者均提供文本 JSON 及同内容的 `structuredContent`。原始状态读取留给可信 Python 使用，不通过 MCP 返回 protobuf 转储或运行时地址。兼容原始视图只隐藏地址，不等同于已做视野过滤的可读状态。连接或数据准备失败返回工具错误，不伪装成空对局。启动方式见运行前提。

[scripts/smoke_observation.py](../../scripts/smoke_observation.py) 可在 RA2YRCpp 服务运行时读取 `GetSystemState`、六个 `ReadValue` 分支及可读状态并输出摘要；它不会调用可能解除 single-step 暂停的直接 `GetGameState`，也不会打印完整状态。

可见性规则以 RA2YRCpp `MapData.cells[].shrouded` 为准；尚未验证 Rift Generator 引起的战雾行为。未进入对局、缺少地图数据或无法解析当前玩家所属方时，单位查询会失败关闭而不是返回未裁剪对象。只读接口不发出游戏命令；其观测结果仍受 RA2YRCpp 快照更新节奏影响。
