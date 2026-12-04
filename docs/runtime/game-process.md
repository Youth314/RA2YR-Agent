# 对局与席位生命周期接口

本页说明 MCP 的对局、席位与进程生命周期工具。它们不经过 RA2YRCpp 协议、不发送游戏指令；观测与操作由 [EnginePort 游戏接口](../engine/README.md)提供。

MCP 注册 8 个生命周期工具：`register_match`、`connect_seat`、`get_seat_keys`、`list_matches`、`start_match`、`stop_match`、`reload_actions`、`sync_actions`。

## `register_match`

读取配置里的目录池或实例列表，校验每个准备目录的席位、端口与共享参数，注册或刷新一场对局，返回 `match_id`、`changed`、`keys_rotated` 与每个席位的 `seat_id`、`seat_index`、目录、端口和持有状态。不返回钥匙。

准备配置未变时重复调用返回同一场对局；`prepare_state.fingerprint` 变化时重建对局并换发钥匙；仅席位名称/服务端口变化时原地更新并关闭旧连接；运行中拒绝任何变化。目录仍被运行中的旧对局占用时拒绝复用；所有进程已退出后才允许新对局接管这些目录。

## `connect_seat`

必填 `key`。钥匙是接管席位的能力：成功后被接管的席位记录到当前会话，工具调用与事件都路由到该席位；旧钥匙立即失效并换发新钥匙，旧持有者无法再用旧钥匙接管。

返回 `match_id`、`seat_id`、`seat_index`；游戏已进入 `in_game` 时附带本地玩家的 `house_id` 与 `country`，否则为 null 并附说明。一个会话同一时间只控制一个席位，接管新席位会释放原席位。被接管的旧持有者不会收到广播，下一次工具调用返回 `seat_taken_over`。

## `reload_actions`

重新读取 `<home>/learning/actions` 下的默认与扩展 Action 文件以及 `<home>/learning/actions.json`，刷新 `tools/list` 并发送 `notifications/tools/list_changed`；不必重启 MCP。运行中的实例继续使用旧代码，新派发使用新目录。仅主持预设可见。Python 模块之外的代码变更仍需重启服务。

## `sync_actions`

把主仓打包的默认 Action 原子同步到 `<home>/learning/actions/default/`，保留用户入口与 `<home>/learning/actions.json` 开关，然后重建目录并发送 `notifications/tools/list_changed`，不必重启 MCP。需要设置 `RA2YR_AGENT_HOME`；未设置时返回错误，因为没有 HOME 时直接使用包内默认。同步失败时旧目录保持可用。仅主持预设可见。

## `get_seat_keys`

只由主持预设发布。返回当前对局的 `match_id` 与每个席位的 `seat_id`、`seat_index`、名称、端口、持有者，以及当前有效的钥匙。不轮换、不改变绑定。主持通过 `send_message` 把钥匙发给目标席位；钥匙失效时重新读取本工具即可。

## `start_match`

必填 `match`。启动配置中所有游戏进程，**不要求席位已被 `connect_seat`**：席位可以在启动后连接，模型掉线不会因此关闭游戏。启动前核对各席目录的地图、引擎与共享对局参数；各席并行启动，逐席返回 `process` 状态（`running`/`starting`/`stopped`/`error`），单个失败不影响其余。结果另含 match 级 `state`（`running`/`starting`/`partial`/`stopped`/`empty`）与 `running`。

启动游戏不等于开始对局：`engine_ready` 只表示观测端口已监听。

## CPU 亲和性

每个席位启动的进程只允许运行在一颗逻辑核上，同一场对局的不同席位分配到不同物理核。分配优先使用 Windows 报出的物理核拓扑：每个物理核取第一颗逻辑核，P 核在前、E 核在后；席位多于物理核时按 `席位 % 物理核数` 回绕。拓扑查询失败时退回偶数逻辑编号（`2 × 席位`），越界按 `2 × (席位 % (逻辑核数 // 2))` 回绕。回绕只发生在核数不足时，说明写在结果的 `note` 里。

席位号来自目录中的 `instance.json`。设置后立即读回掩码。显示包装器使用的 `ddraw.dll` 由本仓库补丁构建，`singlecpu=false` 时不再写进程掩码；spawner 仍会 hook 游戏自己的 `WinMain_LoadSettings`，在启动过程中把进程压到 CPU 0，这一步可能晚于服务端口监听。因此对本次启动的进程，服务就绪后等主窗口出现（有界，最多 30 秒），再读回一次：不一致就重设并再读一次。主窗口产生于该写入之后，确认后分配保持稳定，不按固定时长轮询；已存在的进程直接确认一次。最终读数与重设情况写入结果的 `affinity`（`verified`、`reapplied`，未通过时带 `readback`/`error`）和结构化日志的事件 `game.affinity`。设置失败不阻止启动。

开关与核列表只在运行配置里设置，设置页没有该字段的控件：

```json
"cpu_affinity": {"enabled": true, "cores": [0, 2, 4, 6]}
```

`enabled=false` 完全不改动进程掩码，保持系统默认行为。`cores` 必须非空、不重复、取值 0–62（第 63 位无法用有符号掩码回读），席位按 `cores[席位 % 列表长度]` 取核；给出后不再查询拓扑。

## `list_matches`

列出对局及其实时进程状态：match 级 `state`、各席 `process`（状态、`game_id`、`pid`、`engine_ready`、端口）、`seat_id` 与持有状态。只读；进程死亡后显示为 `stopped`，整场显示 `partial` 或 `stopped`。

## `stop_match`

必填 `match`，可选 `force`。默认向所有席位并行发送系统关闭命令（`WM_SYSCOMMAND`/`SC_CLOSE`）：这个构建把它当作**游戏内退出事件**，由游戏循环在约 3–4 秒后执行退出，因此每个席位等待 5 秒；期间退出则计为 `stopped`，否则**自动终止**并标记 `forced`。不会使用普通窗口关闭（`WM_CLOSE`）：它只销毁窗口，进程继续存活并持有桥接端口，反而失去后续礼貌关闭的手段。`force=true` 跳过礼貌关闭直接终止。

进入结算画面（`STAGE_EXIT_GAME`）后游戏循环已退出，关闭事件不会被处理，此时只能终止。只有所有席位确认停止后才清理钥匙与绑定；仍有实例运行或状态不明时保留对局以便重试。关闭游戏会丢弃未保存的对局进度。

## 身份：`match_id`、`seat_id` 与 handoff

`match_id` 是 MCP 的逻辑分组；`seat_id` 是一个游戏进程实例的身份，格式 `seat-<12 位十六进制>`，与端口无关。每个准备目录的 `handoff.json` 记录当前进程的 `match_id`、`seat_id`、`pid`、启动时间、端口与状态；`instance.json` 仍是准备阶段的静态记录。

启动器在端口就绪后原子写入 handoff。MCP 重启后 `register_match` 读取仍存活的 handoff，复用原来的 `match_id`/`seat_id`，不会把同一进程当成新对局；进程重启则生成新的 `seat_id`。`seat_id`、`match_id` 由 handoff 持久化，session→seat 绑定只保存在 MCP 内存，重启后需重新 `connect_seat`。

## 配置与前提

配置按显式 `--config`、`RA2YR_GAME_CONFIG`、`RA2YR_AGENT_HOME/config/game-runtime.local.json`、仓库内 `config/game-runtime.local.json` 的顺序选择；字段定义见[准备游戏目录](build-and-prepare.md#准备游戏目录)。一份配置可以描述一个目录，也可以描述一场对局（目录池 `instances_root`）：后者由 `register_match` 注册席位，每个席位的目录与服务端口互不共享。目标目录必须存在、含 `game-runtime-manifest.json` 与启动器，否则拒绝操作。

注册会读取 `game-runtime-manifest.json` 的 `prepare_state.fingerprint`，并校验 `spawn.ini`、`spawnmap.ini`、`instance.json`、`ra2yrcpp.json` 与引擎副本 `libra2yrcpp.dll`、`ra2yrcppcli.exe` 的实际哈希是否仍与清单一致；生成文件或引擎副本被改过会拒绝注册。完整目录的复制、替换和全量哈希保护仍由 `prepare_game.py --update` 负责。

## 限制

- 每个席位只管理自己的目录与进程：同一启动器路径下出现多个进程会报错，而不是任选其一；席位之间不共享连接，可同时启动、查询与停止。
- 进程操作依赖 Windows 侧的 PowerShell 与 `taskkill`，只能在能够访问该 Windows 环境时使用。
- 正常关闭请求会让游戏进入自身退出流程；本机实测中进程确实退出，但 Windows 同时记录了 `DDRAW.dll`（DDrawCompat）的应用程序错误。工具据进程是否消失报告 `stopped`，不判断退出过程是否干净。需要排查退出问题时先看该记录。

## 实现位置

- [进程原语](../../src/ra2yr_agent/runtime/process.py)：进程枚举、端口探测、启动、关窗、终止与亲和性读回。
- [亲和性规则](../../src/ra2yr_agent/runtime/affinity.py)：席位到核的分配、配置校验与回退。
- [handoff](../../src/ra2yr_agent/runtime/handoff.py)：进程实例身份的读写与存活判定。
- [实例与配置](../../src/ra2yr_agent/runtime/instance.py)：`game_id` 身份、状态枚举、准备目录校验与 `instance.json` 读取。
- [管理器](../../src/ra2yr_agent/runtime/manager.py)：`start`／`status`／`stop`／`focus`、身份校验与亲和性设置/复核。
- [MCP 服务](../../src/ra2yr_agent/mcp/server.py)：工具声明与分发。
- [离线检查](../../tests/test_game_process.py)：解析、准备目录、身份复用、停止语义、亲和性设置与复核、工具分发；身份测试见 [handoff 测试](../../tests/test_handoff.py)。
