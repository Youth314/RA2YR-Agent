# 通用游戏调试 CLI

## 前置条件与连接

[debug_game.py](../../scripts/debug_game.py) 通过公共 [EnginePort](../../src/ra2yr_agent/engine_port/api.py) 查询已经运行的服务或提交一次明确确认的命令；不会启动、停止或聚焦游戏，不调用任意 Python 方法，不执行表达式。需要现有引擎构建及其 Python 协议绑定；协议绑定加载遵循 EnginePort 自身的存储策略。此 CLI 的强制操作 deadline 依赖 Unix 主线程信号，适合 WSL/Linux；不支持时在建立连接前拒绝执行，不创建超时后仍可能提交命令的后台线程。

连接必须显式提供 `--port`，或同时提供 `--config` 与零起始 `--seat`。配置座位解析复用现有实例目录池/实例列表规则，仅读取配置，不启动进程。默认主机为 `127.0.0.1`；可使用 `--host`。全局选项放在 `query`、`watch`、`call` 子命令之前。

```bash
python3 scripts/debug_game.py --port 14521 query get_game_info
python3 scripts/debug_game.py --config config/game-runtime.local.json --seat 0 query get_player_state
python3 scripts/debug_game.py --port 14521 query query_units --args '{"owner":"self","type_name":"E1"}'
```

## 只读查询和有限观察

`query` 只允许明确白名单：`get_game_info`、`get_player_state`、`get_production_state`、`query_units`、`query_buildings`、`query_groups`、`list_buildable`、`get_map_cells`。`--args` 必须是 JSON 对象，支持参数以 [CLI 派发表](../../src/ra2yr_agent/debug_cli.py) 为准；不支持跨进程池 ID 查询、任意方法、任意配置执行或脚本表达式。查询结果使用 EnginePort 原有可见性和玩家权限规则，CLI 不读取底层对象地址。

```bash
python3 scripts/debug_game.py --port 14521 --timeout 3 --max-bytes 1048576 watch get_production_state --duration 10 --count 10 --interval 1
```

`watch` 重复同一个只读查询，每次成功输出一行完整 JSON；任何失败立即结束，不重试失败操作。默认总时长 10 秒、最多 10 次、间隔 1 秒、单操作 timeout 5 秒、总输出 1 MiB。总时长含构造 EnginePort 和查询时间，不含最后资源关闭；下一次查询的 deadline 为单次 timeout 与总预算剩余时间的较小值，间隔也不超过剩余时间。允许总时长/间隔为 0.01–3600 秒、次数为 1–10000、timeout 为 0.01–120 秒、总输出为 1024–16777216 字节；NaN、无穷或越界值在建立连接前拒绝。计数和时长任一用尽即正常结束。

输出字节预算包括所有 JSONL 行和结尾换行，预留终止错误行空间，不会截断 JSON。结果过大或累计预算不足时返回错误并结束，不能把“没有看到完整结果”视为命令没有执行。CLI 本身没有默认输出文件，不自动写入用户家目录；仅在显式设置 `RA2YR_AGENT_HOME` 时通过既有观测日志接口记录追踪元数据，不记录完整参数或查询快照。

## 一次性写命令与本进程目标选择

`call` 必须包含 `--confirm`，否则在建立连接前拒绝。它只开放明确的单位指令、建筑操作、生产、单位分组和超级武器命令白名单，不开放生命周期管理、任意网络协议命令或任意 Python 方法。每个 CLI 进程只调用一次被选写方法；沿用 EnginePort 的所有权、可见性、阶段、参数和提交确认检查，不绕过其安全边界。超级武器与超时空在单人对局直接发射，联机对局按引擎的网络事件派发；CLI 不绕过这些限制。

**对象池 ID 不能跨 CLI 进程复用。** `call --args` 禁止直接传递 `unit_ids`、`building_ids`、`building_id`、`target_id` 或组引用。必须用 `--select` 描述查询，在同一个 EnginePort 中先读取、要求唯一匹配，再注入本进程 ID。例如下面的命令会真实提交一次停止指令；只有确认目标和影响后才执行。

```bash
python3 scripts/debug_game.py --port 14521 call order_units --confirm --args '{"action":"stop"}' --select '{"unit_ids":{"kind":"units","query":{"type_name":"E1","owner":"self"},"match":{"position":{"x":10,"y":12}}}}'
```

`--select` 的键是写方法需要的 ID 参数，值为 `{"kind":"units"或"buildings","query":{...},"match":{...}}`。`query` 仅支持 `type_name`、`owner`、`visible`；发起者强制 `owner=self`，所有选择都强制当前可见。`match` 可精确比对 `type_name`、`position`、`health`、`is_mine`、`owner_house_id` 公共字段，不能传入旧 ID。每个选择必须恰好一个对象，零个或多个对象都会拒绝，绝不任意挑第一项。带 `unit_ids`/`building_ids` 的参数注入单元素列表，单数 ID 注入整数。目标对象的 `target_id` 可以选择可见的非己方单位或建筑，随后仍由 EnginePort 校验具体指令规则。

建筑示例同样会真实提交一次操作；下面要求当前玩家恰好拥有一个匹配的战争工厂。

```bash
python3 scripts/debug_game.py --port 14521 call set_primary_factory --confirm --select '{"building_id":{"kind":"buildings","query":{"type_name":"GAWEAP","owner":"self"}}}'
```

对同一个选择使用 `set_rally_point` 时通过 `--args '{"x":10,"y":12}'` 提供目的地；单位移动使用 `order_units_to_cell` 与 `--args '{"action":"move","x":10,"y":12}'`，不是不存在的 `move_units` 方法。选择查询与提交之间游戏仍会推进，EnginePort 会重新校验目标；CLI 不承诺目标状态静止，也不把提交回执当作任务完成。

分组名称由 `--args '{"name":"..."}'` 提供，成员仍必须用 `--select` 选取；下面的命令把当前唯一的 E1 命名为 `main`，`query query_groups` 可以复查成员是否仍然有效。

```bash
python3 scripts/debug_game.py --port 14521 call set_group --confirm --args '{"name":"main"}' --select '{"unit_ids":{"kind":"units","query":{"type_name":"E1","owner":"self"}}}'
python3 scripts/debug_game.py --port 14521 query query_groups
```

超级武器与超时空同样只需 `--args`，不需要目标选择；类型序号取自 `get_game_info` 返回的当前玩家 `players[].superweapons`，其中 3、4 必须改用超时空。

```bash
python3 scripts/debug_game.py --port 14521 call launch_superweapon --confirm --args '{"superweapon":0,"x":40,"y":60}'
python3 scripts/debug_game.py --port 14521 call launch_chronosphere --confirm --args '{"source_x":10,"source_y":12,"target_x":40,"target_y":60}'
```

## 结果与错误

成功行为输出包含 `ok`、`trace_id`、`method`、`index`、`result`、`retry=false` 的 JSON；`watch` 使用相同 JSONL 形状。正常完成退出码为 0，操作/预算/连接/选择错误为 2；参数解析错误使用 argparse 的退出码 2 和标准错误帮助信息。调用公开写方法后发生断联、超时、结果序列化或输出预算错误时，错误保守标记 `completion_unknown=true` 和 `retry=false`，必须先检查游戏当前状态，绝不可自动重发。选择阶段失败尚未尝试写方法，因此 `completion_unknown=false`。

操作结束始终尝试 `EnginePort.close()`；关闭失败仅记录观测元数据，不重新连接、不重发查询或命令。deadline 只在调用线程生效；如果进程已有活动的 real-time alarm，则拒绝安装第二个 deadline。错误结果不输出任意传输异常文本，避免泄漏连接凭据；校验和超时错误仅保留有界摘要。

## 离线测试

[测试](../../tests/test_debug_cli.py) 使用 FakePort、真实查询 envelope、模拟时钟及独立的信号 deadline 测试，不连接游戏。可执行以下命令检查确认门禁、目标唯一性、ID 注入、watch 边界、断联不重发、输出上限和关闭责任。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p test_debug_cli.py -v
```
