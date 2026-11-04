# 游戏进程生命周期接口

本页详述 `start_game`、`get_game_status`、`stop_game` 三个单实例进程工具：它们不经过 RA2YRCpp 协议、不发送游戏指令，也不改变任何单位、建筑或经济状态。对局信息由 [EnginePort 游戏接口](../engine/README.md)提供；其余生命周期工具见文末[生命周期工具全貌](#生命周期工具全貌)。

## `start_game`

启动已准备的游戏副本，或在已有实例运行时返回该实例，不会重复启动第二个进程。返回对象包含 `game_id`、`pid`、`state`、`engine_ready`、`port`、`directory` 与 `affinity`。

启动游戏不等于开始对局：`engine_ready` 只表示观测端口已监听。

## CPU 亲和性

每个席位启动的进程只允许运行在一颗逻辑核上，同一场对局的不同席位分配到不同物理核。分配优先使用 Windows 报出的物理核拓扑：每个物理核取第一颗逻辑核，P 核在前、E 核在后；席位多于物理核时按 `席位 % 物理核数` 回绕。拓扑查询失败时退回偶数逻辑编号（`2 × 席位`），越界按 `2 × (席位 % (逻辑核数 // 2))` 回绕。回绕只发生在核数不足时，说明写在结果的 `note` 里。

席位号来自目录中的 `instance.json`；`start_game` 使用配置里的 `seat`。设置后立即读回掩码。显示包装器使用的 `ddraw.dll` 由本仓库补丁构建，`singlecpu=false` 时不再写进程掩码；spawner 仍会 hook 游戏自己的 `WinMain_LoadSettings`，在启动过程中把进程压到 CPU 0，这一步可能晚于服务端口监听。因此对本次启动的进程，服务就绪后等主窗口出现（有界，最多 30 秒），再读回一次：不一致就重设并再读一次。主窗口产生于该写入之后，确认后分配保持稳定，不按固定时长轮询；已存在的进程直接确认一次。最终读数与重设情况写入结果的 `affinity`（`verified`、`reapplied`，未通过时带 `readback`/`error`）和结构化日志的事件 `game.affinity`。设置失败不阻止启动。

开关与核列表只在运行配置里设置，设置页没有该字段的控件：

```json
"cpu_affinity": {"enabled": true, "cores": [0, 2, 4, 6]}
```

`enabled=false` 完全不改动进程掩码，保持系统默认行为。`cores` 必须非空、不重复、取值 0–62（第 63 位无法用有符号掩码回读），席位按 `cores[席位 % 列表长度]` 取核；给出后不再查询拓扑。

## `get_game_status`

可选参数 `game_id`。返回当前实例及其 `state`：

| 字段 | 含义 |
|---|---|
| `state` | `running` 表示存在由本配置目录启动的进程；`stopped` 表示不存在 |
| `engine_ready` | 观测端口接受连接；与是否进入对局无关 |
| `pid` | 当前系统进程号，仅用于诊断 |

没有进程时返回 `{"state": "stopped", "game": null}` 并附带 `directory`、`port`。传入未知 `game_id` 会报错，而不是静默返回空。

## `stop_game`

必填 `game_id`，可选 `force`。默认发送系统关闭命令（`WM_SYSCOMMAND`/`SC_CLOSE`）：这个构建把它当作**游戏内退出事件**，由游戏循环在约 3–4 秒后执行退出，因此等待 5 秒；期间退出则返回 `stopped=true`、`forced=false`，否则**自动终止**并返回 `forced=true`，调用方不需要再调一次。不会使用普通窗口关闭（`WM_CLOSE`）：它只销毁窗口，进程继续存活并持有桥接端口，反而失去后续礼貌关闭的手段。`force=true` 跳过礼貌关闭直接终止。终止后若进程仍未消失，返回 `stopped=false` 并说明需要人工检查。

进入结算画面（`STAGE_EXIT_GAME`）后游戏循环已退出，关闭事件不会被处理，此时只能终止，返回的 `forced=true` 属预期。多席位对局要先结束整局再关进程，`stop_match` 因此**并行**向所有席位发起关闭，避免先退出的席位把其余席位推进结算画面。

关闭游戏会丢弃未保存的对局进度。进程退出阶段的实现细节与异常排查见[游戏侧运行环境](README.md)。

## `game_id`

对外的进程句柄，形如 `game-<32 位十六进制>`。内部同时绑定 PID、进程创建时间和启动器绝对路径，因此 PID 被系统复用后不会被当成同一个游戏：身份不一致时拒绝停止，并重新分配新的 `game_id`。

`game_id` 只保存在当前 MCP 进程内。服务重启后无法恢复旧句柄，需重新调用 `get_game_status`／`start_game` 获取新值；多席位对局改用 `list_matches`／`start_match`。

## 席位

同一场对局可以有多个席位，每个席位由一份准备目录与一个服务端口组成。`connect_seat` 接受一把席位钥匙：认领成功后旧钥匙立即作废并返回新钥匙，同一场对局中一个调用方只控制一个席位；它同时幂等启动该席位的事件接收，并在游戏已进入 `in_game` 时尽力返回本地玩家的 `house_id` 与 `country`，否则返回空值并注明“尚未开局”。事件带有目标会话与席位纪元，只有当前持有者会收到；被接管的会话收到 `seat_lost`，之后的调用被拒绝。

单席位同样需要先调用 `connect_seat` 接管席位；注册表里还没有席位时，先调用 `get_current_match` 取得钥匙。`get_current_match` 只为未认领的席位返回钥匙，已被认领的席位需用 `rotate_seat` 换发；每个席位还会带上其准备目录 `spawn.ini` 的配置声明（`PlayerCount`、`Side`、`Color`、`Credits`、`GameSpeed`、`TechLevel`、`ShortGame`、`FogOfWar` 与起始路点），这是准备时的声明，不是实时观测。

`start_match` 会先核对每个席位都已有 agent 认领且事件接收已启动，未就绪时拒绝起局，并指出缺的是哪几席。

## 配置与前提

配置按显式 `--config`、`RA2YR_GAME_CONFIG`、`RA2YR_AGENT_HOME/config/game-runtime.local.json`、仓库内 `config/game-runtime.local.json` 的顺序选择；字段定义见[准备游戏目录](build-and-prepare.md#准备游戏目录)。一份配置可以描述一个目录，也可以描述一场对局（目录池 `instances_root`）：后者由 `get_current_match` 注册席位，每个席位的工具句柄、目录与服务端口互不共享。目标目录必须存在、含 `game-runtime-manifest.json` 与启动器，否则拒绝操作。

这里只做结构检查，不重新校验文件哈希；完整性校验由 `prepare_game.py --update` 负责。

## 限制

- 每个席位只管理自己的目录与进程：同一启动器路径下出现多个进程会报错，而不是任选其一；席位之间不共享连接，可同时启动、查询与停止。
- 进程操作依赖 Windows 侧的 PowerShell 与 `taskkill`，只能在能够访问该 Windows 环境时使用。
- 正常关闭请求会让游戏进入自身退出流程；本机实测中进程确实退出，但 Windows 同时记录了 `DDRAW.dll`（DDrawCompat）的应用程序错误。工具据进程是否消失报告 `stopped`，不判断退出过程是否干净。需要排查退出问题时先看该记录。

## 生命周期工具全貌

MCP 注册 11 个生命周期工具：

- `start_game`、`get_game_status`、`stop_game`：本页详述的单实例进程工具。
- `connect_game`：单实例命令通道连接；多席位对局改用 `connect_seat`。
- `connect_seat`：凭席位钥匙接管一个玩家席位。
- `list_matches`、`get_current_match`、`start_match`、`stop_match`、`rotate_seat`、`release_host`：对局与席位管理，使用流程见[插件说明](../plugin/README.md#开一局多人游戏)。

`start_game`、`get_game_status`、`stop_game`、`connect_game` 在多席位对局中会被拒绝，改用 `list_matches`、`start_match`、`stop_match`；`connect_game` 只在独立 MCP/单实例模式发布，两个自带 DSH 预设都不发布。其余工具按单实例或对局模式可用。

## 实现位置

- [进程原语](../../src/ra2yr_agent/runtime/process.py)：进程枚举、端口探测、启动、关窗、终止与亲和性读回。
- [亲和性规则](../../src/ra2yr_agent/runtime/affinity.py)：席位到核的分配、配置校验与回退。
- [实例与配置](../../src/ra2yr_agent/runtime/instance.py)：`game_id` 身份、`game_id` 状态枚举、准备目录校验与 `instance.json` 读取。
- [管理器](../../src/ra2yr_agent/runtime/manager.py)：`start`／`status`／`stop`／`focus`、身份校验与亲和性设置/复核。
- [MCP 服务](../../src/ra2yr_agent/mcp/server.py)：工具声明与分发。
- [离线检查](../../tests/test_game_process.py)：解析、准备目录、身份复用、停止语义、亲和性设置与复核、工具分发；分配规则见[亲和性测试](../../tests/test_affinity.py)。
