# EnginePort 只读观测接口

`ra2yr_agent.engine_port.EnginePort` 是预先编写 Action 可引用的稳定入口；RA2YRCpp 命令、HTTP 与 protobuf 细节留在 `engine` 实现层。服务只向本机 `127.0.0.1` 默认端口 `14521` 发送二进制 protobuf HTTP 请求，不提供游戏控制操作。

## 运行前提

先按[游戏侧运行环境](../game-runtime.md)构建并准备游戏副本，再从仓库根目录运行 `python3 scripts/run_mcp.py` 启动 stdio MCP 服务。也可以直接设置 `PYTHONPATH=src` 并运行 `python3 -m ra2yr_agent.mcp.server`。`RA2YR_HOST`、`RA2YR_PORT` 和 `RA2YR_TIMEOUT` 可覆盖连接参数；主机必须是 loopback 地址。默认 protobuf 模块来自 `build/game-runtime/engine/src/protocol`，自定义构建目录用 `RA2YR_PROTOCOL_PATH` 指定。

## Python API

- `get_system_state()` 调用 `GetSystemState` 并保留返回字段；RA2YRCpp 当前可能不填写声明的连接 host/port 与队列 size，连接列表也可能因服务端异步填充而不完整。
- `get_game_state()` 用 `ReadValue.game_state` 读取当前快照，避免 `GetGameState` 在 single-step 配置下解除暂停的副作用。
- `get_game_state_endpoint()` 调用上游 `GetGameState` 原命令；仅在明确接受该 single-step 副作用时使用。
- `read_value(field)` 支持 `game_state`、`map_data`、`initial_game_state`、`event_buffer`、`map_data_soa`、`load_state` 六个上游分支；每个请求只选择一个分支。
- `query_units(owner_id=None, filters=(), fields=None, limit=50)` 只查询在已探索单元格中的步兵、车辆和飞机。它先按 `MapData.cells[].shrouded` 裁剪，再按所属方与白名单字段过滤，最后应用结果上限；过滤仅支持 `eq` 和 `in`，最多十项，limit 为 1–200。

公开 protobuf 视图保持上游字段名与非指针值，但隐藏字段名为 `pointer_*` 的运行时地址，以及 `House.self`、`Factory.owner/object/queued_objects` 等被上游声明为非指针名的地址字段。查询结果只使用 `House.array_index` 作为 `owner_id`；`House.faction` 不是所属方标识。

## MCP 工具与限制

stdio MCP 服务目前只注册 `query_units` 工具，输入遵循同一套所属方、投影字段、有限过滤和结果上限。原始状态读取留给可信 Action 使用，不通过 MCP 返回 protobuf 转储或运行时地址。`scripts/smoke_observation.py` 可在 RA2YRCpp 服务运行时读取 `GetSystemState` 与六个 `ReadValue` 分支并输出摘要；它不会调用可能解除 single-step 暂停的直接 `GetGameState`，也不会打印完整状态。

可见性规则以 RA2YRCpp `MapData.cells[].shrouded` 为准；尚未验证 Rift Generator 引起的战雾行为。未进入对局、缺少地图数据或无法解析当前玩家所属方时，单位查询会失败关闭而不是返回未裁剪对象。只读接口不发出游戏命令；其观测结果仍受 RA2YRCpp 快照更新节奏影响。
