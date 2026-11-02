# 启动、命令行与故障排查

本页包含实验目录的命令行操作和排错信息。首次构建与准备见[构建与准备游戏目录](build-and-prepare.md)，MCP 进程工具见[游戏进程生命周期接口](game-process.md)。

### 游戏工具突然从会话里消失

MCP 子进程的传输关闭后，DSH 会移除该服务器发布的工具。Host 控制台会打印 `dsh-ra2yr-agent: MCP server "ra2yr" disconnected` 并重放子进程最后 20 行 stderr；插件的下一次调用会自动重新连接并重试一次，不需要重载插件。若重连持续失败，先看那段 stderr 里的 Python traceback。

## 启动与清理

进程管理位于 [runtime 包](../../src/ra2yr_agent/runtime/manager.py)，同时提供给 MCP 的[游戏进程生命周期接口](game-process.md)和下面的命令行。启动经 PowerShell 与绝对路径完成，`cmd /c start` 从 WSL 启动会静默失败；进程归属按可执行文件路径核对，其他目录中的同名程序不会被误杀。

```bash
python3 scripts/run_game.py start      # 启动并等待探针端口
python3 scripts/run_game.py status     # 报告进程与端口
python3 scripts/run_game.py focus      # 把游戏窗口置前
python3 scripts/run_game.py stop       # 强制结束本目录启动的进程
```

服务在启动后约三秒开始监听，`start` 默认最多等待 60 秒。命令行 `stop` 直接强制终止归属进程；MCP 的 `stop_game` 默认先请窗口管理器退出游戏，进程不退时自动终止并返回 `forced=true`，两者差异见[游戏进程生命周期接口](game-process.md)。`taskkill` 的中文输出按容错解码读取。

`start` 同时输出按席位分配到的核，例如 `Affinity: cpu 2 (mask 4)`；`Affinity: not verified ...` 表示读回掩码与目标不一致，`Affinity: not applied ...` 表示没有可用的席位或设置被拒。现场核对用 `(Get-Process -Id <pid>).ProcessorAffinity`，规则与开关见[CPU 亲和性](game-process.md#cpu-亲和性)。

源安装的全屏 DDrawCompat 方案可能在失焦时暂停主循环，帧号不推进而状态仍可读取，此时可用 `focus` 置前。选择本项目[窗口化配置](display.md#窗口化与回退)后，目标是允许失焦继续推进；应以连续帧号和异步命令实测为准，不能把服务端口仍监听当作游戏正常运行。

## CLI 行为与限制

使用显式 `--help`、`--list-commands` 或 `--name`。无参数运行会进入默认 easy-setup，其中包含 DLL 注入。`--name` 在发送前建立客户端连接，连接或发送失败时在 stderr 输出原因并返回退出码 1；`--list-commands` 成功仍返回 1，`--help` 返回 0。判定请求结果以退出码和 stderr 为准，stdout 可能包含 websocketpp 的连接日志。

无服务时的实际结果为退出码 1、stderr `failed to send command: failed to open connection, state=4`，并可能伴随连接未建立时的 `failed to close gracefully` 告警。该路径的启动调用与退出码是本仓库对上游 CLI 的本地修改，登记见[来源清单](../../vendor/ra2yrcpp/SOURCES.json)。

对活动对局的实际结果：`GetSystemState` 返回 `state.directory`（即实验目录）和两条连接；`GetGameState` 在 `stage` 为 `STAGE_INGAME` 时返回 `currentFrame`、`objects`、`houses` 等，其中恰有一个 house 的 `currentPlayer` 为真。地图加载期间 `state` 为空，应以 `stage` 判断是否进入对局。

## 多人同步证据

用 `python3 scripts/analyze_multiplayer_desync.py --help` 查看只读分析器的实际参数格式。`sync` 接受两个带席位标签的 SYNC 转储；`timeline` 可重复接收玩家或宿主会话记录路径，并按 `Asia/Shanghai` 展示时间。

SYNC 比较包括帧、头部 CRC、offending event、对象表与地图层，并保留重复 CRC 行和编码诊断；时间线只抽取 `mcp__ra2yr__` 调用及白名单参数/回执，不读取聊天正文。连接拒绝与超时分开标记，若该席位之前有成功帧回执，则附上最后成功帧。输出用于呈现差异，不推断唯一根因。

输入有大小上限：每份 SYNC 32 MiB，会话压缩数据 64 MiB、解压后 128 MiB、单条记录 4 MiB。分析过程不改写原始证据。游戏检测到不同步时会在各自目录写出 `SYNC*.TXT`；同时保留两侧文件才能并排定位分节差异。

双席位状态对照用 `python3 scripts/compare_seats.py --config <配置> --raw --cell x,y --duration 30`。它持续并发读取两席，只比较**两席都报告过的相同帧号**，逐帧比对血量、维修位与资金，输出分歧或“没有共同帧”；`--raw` 读取各自模拟中的对象，不受战争迷雾影响，不使用 `--raw` 时只能比较本席可见对象。配合[结构化日志](logging.md)的 `trace_id` 可把一次命令的 Python 记录与引擎阶段串起来。

## 实验能力

实验性逐 House 接管命令默认不注册，且不属于常规 Python API 与 MCP 工具。它会改变对局状态，限制和恢复边界见[实验性逐 House 接管命令](../engine/experimental-house-control.md)。

## 故障排查

- `GetGameState` 返回空 `state`：地图还没加载完，等待 `stage` 变为 `STAGE_INGAME` 后重试。
- 帧号不推进：先查是否进入对局、是否人为暂停；source 显示方案失焦可能暂停，可用 `run_game.py focus` 排查。窗口化仍失焦暂停时，核对加载的 DLL、有效 exe 配置段及 `CNC_DDRAW_CONFIG_FILE`，不要只看窗口外观。
- 多人 `set_building_repair` 发送后连接中断或缺少回执：结果未知；该入口使用 `REPAIR` toggle，禁止盲目重发。重新读取双方的 `being_repaired`、生命值和资金后再判断。
- `ra2yrcpp.log` 出现大量 `unknown TypeClass: 18`：解析器未处理 `AbstractType::IsotileType`，属常态噪声，不影响其他类型。
- 实验目录出现清单外文件：游戏自身写出的 `ra2yrcpp.log`、`DDrawCompat-*.log` 和崩溃报告；`--update` 会列出但不处理它们。
- 目录池配置下 `run_game.py` 报“describes a directory pool”：这个命令行只操作单一目录，改用 `run_game.py --target <已准备目录> …`，或用 MCP 的 `start_match`/`list_matches`。
- 同机多实例中一方停在加载：核对两份 `spawn.ini` 是否互指（各自的 `[Settings] Port`、对方的 `[OtherN] Ip/Port`），并确认 `Protocol`、`Seed` 与地图一致；空的 `[OtherN]` 段会被当成一名人类玩家，未使用的段必须整段删除。开赛前可运行 `python3 scripts/verify_match.py --config <配置>` 一次核对，`start_match` 也会拒绝不一致的席位。
- 第二个实例刚启动就退出、已有窗口被拉到前台：说明该目录的启动器仍带应用单实例互斥，确认它是由准备脚本生成的。
- 多实例连不上自己的服务端口：每个目录的 `port` 与各席位 `udp_port` 必须唯一；端口被占用时 socket 绑定失败不会报错，表现为连接被拒绝，先用 `run_game.py status` 核对实际端口。
- 关闭需要强制终止：礼貌关闭是游戏内事件，约 3–4 秒后生效；若席位已进入结算画面则不再响应，工具会终止并标记 `forced`。多席位请用 `stop_match` 一次关闭全部席位，不要逐个关——先关的席位会让对局结束，其余席位随即进入结算画面。
- 席位绑核失败或掩码被改回：结果的 `affinity` 会带 `error` 或 `readback`，先用 `(Get-Process -Id <pid>).ProcessorAffinity` 核对现场，再按[CPU 亲和性](game-process.md#cpu-亲和性)检查开关、核列表，以及是否有其他程序再次设置掩码。

- 删除 `/mnt/d` 下的实验目录后仍报存在或无法删除：WSL 对 drvfs 的目录缓存不一致，从 WSL 侧删除，必要时 `wsl --shutdown` 后重试，不要用 Windows 资源管理器删。

验收或实验结束后，按[开发说明](../development.md#验收环境清理与归档)归档证据并清理临时构建、测试实例、测试 HOME 与测试配置；默认构建保持唯一。

## 文件职责

- [来源清单](../../vendor/ra2yrcpp/SOURCES.json)与[来源校验入口](../../scripts/vendor_sources.py)：第三方来源、许可、原始文件记录和本地差异校验。
- [构建入口](../../scripts/build_engine.py)：固定源码检查、构建和产物检查。
- [显示构建入口](../../scripts/build_ddraw.py)：从 vendor 源码构建补丁版 cnc-ddraw，并写出构建清单。
- [准备入口](../../scripts/prepare_game.py)：外部输入检查、游戏目录制备与就地更新。
- [同局一致性校验](../../scripts/verify_match.py)：核对各席位目录的地图、引擎、共享对局参数与端口互指。
- [进程运行时](../../src/ra2yr_agent/runtime/manager.py)：实验目录的启动、状态查询、窗口置前与进程清理，并提供 MCP 生命周期工具。
- [亲和性规则](../../src/ra2yr_agent/runtime/affinity.py)：席位到逻辑核的分配、配置校验与回退。
- [运行入口](../../scripts/run_game.py)：上述能力的命令行封装。
- [配置示例](../../config/game-runtime.example.json)：运行环境的字段定义。
- [构建测试](../../tests/test_build_engine.py)、[准备测试](../../tests/test_prepare_game.py)、[进程测试](../../tests/test_game_process.py)和[亲和性测试](../../tests/test_affinity.py)：离线路径保护、文件处理、基础产物校验、进程归属解析、生命周期语义与绑核规则。

离线检查入口见[开发说明](../development.md#检查)。它们不启动游戏；程序能编译或 CLI 能显示帮助，不能代替对局状态验收。
