# 引擎接入

`ra2yr_agent.engine_port.EnginePort` 为可信 Python 代码提供可读字典；RA2YRCpp 命令、HTTP、protobuf 和地址关联留在内部实现。`game_python` 的 worker 通过这些公开方法与游戏交互，不直接使用内部协议客户端。

UI 动作层的入口见 [UI 动作层](ui/README.md)：执行约定、能力清单与边界记录都在其中。

本页只描述接入边界与运行前提。各能力怎么调用见 [game_python API](ui/game-python-api.md) 与 [MCP 服务](../mcp/README.md)，错误与回执语义见 [game_python 工具](../mcp/game-python.md)。事件语义与覆盖范围见[通用事件推送](events.md)，hook 安装细节见[游戏事件 Hook 实现边界](event-hooks.md)；EVA 来源与事件映射见 [EVA 来源](eva-sources.md)，P0 实机验收见 [EVA P0 测试](eva-p0-tests.md)；地图信标的原生对象与同步方式见[地图信标](beacons.md)。

## 运行前提

先按[游戏侧运行环境](../runtime/README.md)构建并准备游戏副本，再从仓库根目录运行 `python3 scripts/run_mcp.py` 启动 stdio MCP 服务；也可设置 `PYTHONPATH=src` 并运行 `python3 -m ra2yr_agent.mcp.server`。服务默认向本机 `127.0.0.1:14521` 发送二进制 protobuf HTTP 请求。`RA2YR_HOST`、`RA2YR_PORT`、`RA2YR_TIMEOUT` 可覆盖连接参数；主机必须是 loopback 地址。默认生成绑定来自 `build/game-runtime/engine/src/protocol`，`RA2YR_PROTOCOL_PATH` 可指定包含绑定的其他目录。

原生 DLL 与 Python 绑定必须来自同一次构建；旧 DLL 缺少新增字段时，protobuf 的默认值会被当作真实值（例如集结点 `(0,0)`、`game_mode` 变成 `campaign`），不要混用版本。

## 修改接口时

修改 EnginePort 的方法、参数、返回结构或错误约定时，同步更新[游戏 Python 接口](ui/game-python-api.md)与相关测试。

## 职责边界

EnginePort 只承载游戏原生的事件、操作与数据投影：原样暴露引擎已有能力，并修正当前会误导调用方的投影错误。组合、聚合、策略、兜底搜索与轮询检查属于上层（`game_python` 语义命令、模型脚本与客户端流程）。

放入 EnginePort 前依次确认：引擎是否已有该事件、操作或字段；不放进 EnginePort 是否会让每个调用方各写一遍或写不对；是否属于返回错误、缺漏或误导的正确性修复。三者都不是时由上层实现。开局即用、且缺失时所有上层调用都会变复杂的便利可以留下，但文档要标注它是客户端便利，不是引擎语义。

引擎没有的事件不在这里伪造：通用单位掉血、采矿车闲置、指令失败都没有对应的原生事件；需要这类信息时，由调用方通过 `game_python` 主动查询或判断，不在 EnginePort 里轮询状态并合成事件。

## 使用方式

```python
from ra2yr_agent.engine_port import EnginePort, GameStage, Mission

engine = EnginePort()
info = engine.get_game_info()  # 查询自动先检查并刷新当前帧
own = engine.get_player_state()
units = engine.query_units(owner="self", fields=["type_name_zh", "mission"])
```

观测与命令接口顺序调用，不提供跨线程同步。事件接收使用独立后台线程，不更新观测缓存；订阅回调应快速返回，不在回调中并发调用观测或命令接口。各次查询可能跨游戏帧，需检查返回的 `frame`，不能把连续调用当作原子事务。返回字典及嵌套内容均为副本，调用方修改不会改变缓存或池。

## 连接生命周期

MCP 服务的生命周期与游戏进程相互独立：游戏可以被关闭、重启或替换。异步命令需要保持打开的连接，因此 `EnginePort` 把它们交给一层独立的连接管理，而不是把「上一次命令结果未知」永久记录在实例上。

- 命令通道在首次需要时自动建立；`attach_game()` 可以显式重建，返回 `instance_id`、`previous_instance_id` 与 `restarted`。
- 观测不经过命令通道：每次查询都是独立的 HTTP 请求，游戏在运行即可读取，不需要先附着。游戏未运行时返回可操作的提示（先由 MCP 层 `connect_seat` 绑定席位），而不是裸套接字错误。
- 事件流不跟随席位绑定，而是跟随游戏本身：端口未监听时等待，游戏出现后连接，退出后断开，见[事件推送](../engine/events.md#断连缺口与退出)。这样开局阶段的事件不会因为等待显式附着而错过。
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

`refresh_state(*, force=False)` 返回 `{"stage", "frame", "refreshed"}` 这样的摘要。`refreshed=true` 表示本次完成了整轮缓存与对象池刷新；`false` 表示复用此前成功刷新过的同帧观测。

每个有效查询都先调用该方法。当前协议没有帧号专用入口，每次仍须读取 `ReadValue.game_state`，才能比较阶段、帧号和 House 签名；键未变化且上次完整刷新成功时，不再读取地图或初始类型目录，也不重新转换字段。这不是同帧零通信，游戏状态本身仍会传输。

新帧或签名变化时完整读取所需地图和类型目录，并刷新全体当前可见对象，不按响应数量裁剪。`force=True` 可在同帧强制重读。默认命中缓存时，同帧内改变的资金、可见性或对象字段不会再次更新；首次刷新时地图或身份未准备好会报错，后续同帧调用重试，而不是把失败当作已完成刷新。任何读取或转换失败都会使缓存失去可用状态，不静默返回陈旧结果。

未进入对局时，刷新清空对象池，信息查询保留阶段与帧号，玩家名单为空，己方状态 `player=None`。未知阶段明确报错。只使用 `ReadValue`，不调用可能解除 single-step 暂停的直接 `GetGameState`。

游戏状态、地图和必要时初始类型目录是分别读取的，不保证共同帧号；返回的 `frame` 代表游戏状态采样帧。

## 对象池与可见性

每个 `EnginePort` 有固定 65,536 槽位的字典池。内部按地址关联，空闲槽位以最小堆复用，公开 ID 独立递增，不因槽位复用或重置而复用旧值。ID 仅在这个实例中有效。

完整原始对象列表用于内部存活跟踪，不以离图、运输中或失去可见性推断销毁。原始对象消失后槽位可回收；`visible=false` 不承诺仍存活，历史记录消失也不是销毁通知。容量满时不静默淘汰仍存活登记。

离开对局、帧号倒退或 House 地址/编号/当前玩家签名变化时清空池，使旧 ID 失效。不能可靠识别两次采样间发生的地址复用、快速同签名切局或读档。类型目录缺失时内部读取 `ReadValue.initial_game_state`，核对初始帧和 House 集合再关联类型，不暴露初始对象情报。

对象是否登记使用原生 `AltCellFlags` 的 `Mapped` 位（导出为 `shrouded`），并复现引擎的地形高度投影：每层高 104 leptons；偶数层把查询格两轴各减 `n/2`，奇数层各减 `ceil(n/2)`，首个格未 `Mapped` 时再检查东南邻格。判断只使用 `Mapped` 位与上述投影，不使用 `Visibility`、`Foggedness` 等绘制状态。单位按投影后的格判断；建筑按实际占地格的投影结果判断，任一格可见即整栋登记，因此 `position` 仍是建筑中心格。己方（当前玩家）存活、在地图上且非 limbo 的单位和建筑始终登记，不受 `Mapped` 位滞后或缺失影响；全量快照和可见对象 diff 都保留它们。地图格的 `shrouded` 与 `visible` 都来自地面格的原始 `Mapped` 位，互为反值，不做高度投影；上面的投影只用于判断对象是否登记。地形格贴图会被抬高绘制，所以格子的探索位与它贴图覆盖的像素不保证一致。其余在地图上、非 limbo、有位置且当前可见的对象才更新公开字段；历史不可见对象的字段冻结在最后可见帧，筛选也使用这些旧值。未见过的隐藏对象不会登记。

## 内部诊断

公开 `EnginePort` 不提供原始 proto 读取或原始视图类型。调试读取由内部 `RA2YRCppObservationReader` 承担；[冒烟脚本](../../scripts/smoke_observation.py) 同时检查内部原始入口与拆分后的公开接口，只打印摘要，不调用直接 `GetGameState`，不下达命令或启停游戏。
