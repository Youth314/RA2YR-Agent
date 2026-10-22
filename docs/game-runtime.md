# 游戏侧运行环境

## 组成与来源

使用 Steam 游戏资源、独立 CnCNet spawner 和启动时加载的 ra2yrcpp DLL。实验程序与可变文件位于独立目录，Steam 安装作为资源输入。

[ra2yrcpp 源码快照](../vendor/ra2yrcpp/) 包含官方基线 `ee215f5a01f709c52b1fe4dd333d16cbe5d5f146` 及 10 个递归依赖，共 5337 个上游文件，约 62.6 MiB。普通 clone 即包含这些源码，无需递归初始化 submodule。快照保留原文件字节和执行位；上游 `.gitignore`、`.gitmodules`、`.gitattributes` 均添加 `.upstream` 后缀，仅供参考。

组件 URL、固定提交、许可证、逐文件原始哈希与模式及 `local_changes` 声明统一维护在[来源清单](../vendor/ra2yrcpp/SOURCES.json)。[来源校验入口](../scripts/vendor_sources.py)校验来源声明、实际文件及本项目维护的差异。独立 fork 目录仅供参考，不作为构建输入。

ra2yrcpp 主库按 GPL 管理，依赖分别遵循其自身许可；根 MIT 仅适用于本项目自有部分。固定提交的 YRpp 未找到明确授权，来源清单标记为 `not-found` / `unverified`；本地导入经用户知情允许，对外分发前须确认授权，不视为受 MIT 或 GPL 覆盖。

DLL、官方 CLI 和 addscn 从同一源码构建。spawner 使用经 SHA-256 校验的外部归档，文件取自 `release/cncnet/`；归档版本识别依赖哈希，而非可漂移的 latest 标签。

## 构建

在 WSL 中运行，使用 CMake、make、MinGW i686、protoc 3.21.12 及对应 Windows 32 位 protobuf/zlib 库。Windows 运行程序通过现有 PowerShell 和 Python 调用。

从仓库根目录构建：

```bash
python3 scripts/build_engine.py --jobs 4
```

[构建入口](../scripts/build_engine.py)从 vendor 快照构建目标静态 protobuf，再构建 DLL、CLI、addscn。原生 protoc 与目标库分别处理。为避免重复 VERSIONINFO，脚本只从输出目录中的 libwinpthread.a 副本移除 version.o；系统库保持原样。上游 CMake 即使关闭 tests 仍会获取独立固定的 GoogleTest，因此 vendor 快照不等于完全离线构建，首次配置可能联网。

默认输出在 `build/game-runtime/`，日志记录命令与编译输出，`artifacts/manifest.json` 记录版本、实际源码指纹、本仓库 revision/dirty、工具链、架构、导入依赖和文件哈希。

构建入口默认要求新目录，已有产物保留，此时用 `--build-dir` 指定另一个输出目录：

```bash
python3 scripts/build_engine.py --build-dir build/game-runtime-new --jobs 4
```

对已配置过的目录做增量重建时加 `--reuse`，该模式要求目录中已有引擎配置，会复用已获取的 GoogleTest 并覆盖目录中的产物：

```bash
python3 scripts/build_engine.py --build-dir build/game-runtime --reuse --jobs 4
```

## 准备游戏目录

参照[配置示例](../config/game-runtime.example.json)填写 `config/game-runtime.local.json`；该个人配置被 Git 忽略。

| 字段 | 含义 |
|---|---|
| `source_dir` | Steam 游戏安装目录，使用绝对 WSL 路径 |
| `target_dir` | 实验目录，使用绝对 WSL 路径 |
| `spawner_archive` | 已核验的 yr-patches.zip，使用绝对 WSL 路径 |
| `map_file` | 已解包的纯 INI 地图，使用绝对 WSL 路径 |
| `artifacts_dir` | 含构建清单和程序的产物目录，使用绝对 WSL 路径 |
| `windows_python` | 运行上游 patch 工具的 Windows Python 程序路径 |

地图 .mmx/.yro 是容器，不能直接当作 `map_file`。准备入口复制所提供的解包地图并记录来源和哈希。

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json
```

[准备入口](../scripts/prepare_game.py)默认要求新目标且不与源目标重叠，在新目录中完成资源链接、程序部署、loader 生成和配置写入。失败时保留部分目录供检查，重新执行前需选择新目标或明确处理旧目录。

已准备的目录改用 `--update` 就地刷新：先按清单校验现有内容，硬链接查是否仍指向源文件、其余查哈希，被修改即拒绝；再只替换变化项并重算清单。缺失项会重建，清单外的文件只报告不动，因为游戏自身会在该目录写日志和崩溃报告。

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json --update
```

| 实验目录内容 | 用途与管理方式 |
|---|---|
| `*.mix` | 图像、音效、规则等静态资源，硬链接到 Steam 安装 |
| `BINKW32.DLL`、`Blowfish.dll`、`ddraw.dll` | 游戏运行依赖，独立复制 |
| `RA2MD.INI`、`DDrawCompat.ini` | 从安装复制的显示配置，实验目录中独立保存 |
| `gamemd-spawn.exe`、`cncnet5.dll` | 固定指纹归档中的非 hardened spawner |
| `gamemd-spawn-ra2yrcpp.exe` | 上游 patch 工具生成的启动程序 |
| `libra2yrcpp.dll` | 游戏进程内的 hooks、状态读取与 WebSocket 服务 |
| `ra2yrcppcli.exe`、`addscn.exe` | 官方 CLI 与 loader 制备工具 |
| `spawnmap.ini`、`spawn.ini` | 测试地图及单玩家对内置 AI 的固定对局配置 |
| `ra2yrcpp.json` | 探针配置，仅允许本机连接，端口 14521 |
| `_setup/` | 所用上游 patch 脚本、补丁输入与执行日志 |
| `game-runtime-manifest.json` | 文件角色、链接/复制/生成方式、来源与哈希清单 |

硬链接共享底层内容，修改实验目录中的 MIX 也会修改原安装。准备入口只链接并读取这些资源；编辑资源时应先用独立复制件替代。程序、配置、地图和日志均与原安装分离。MIX 链接要求源目标位于同一文件系统。

## 启动与清理

进程管理位于 [runtime 包](../src/ra2yr_agent/runtime/manager.py)，同时提供给 MCP 的[游戏进程生命周期接口](interfaces/game-process.md)和下面的命令行。启动经 PowerShell 与绝对路径完成，`cmd /c start` 从 WSL 启动会静默失败；进程归属按可执行文件路径核对，其他目录中的同名程序不会被误杀。

```bash
python3 scripts/run_game.py start      # 启动并等待探针端口
python3 scripts/run_game.py status     # 报告进程与端口
python3 scripts/run_game.py focus      # 把游戏窗口置前
python3 scripts/run_game.py stop       # 强制结束本目录启动的进程
```

服务在启动后约三秒开始监听，`start` 默认最多等待 60 秒。命令行 `stop` 直接强制终止归属进程；MCP 的 `stop_game` 默认先请求窗口正常关闭，失败时才在 `force=true` 时终止，两者差异见[游戏进程生命周期接口](interfaces/game-process.md)。`taskkill` 的中文输出按容错解码读取。

**游戏窗口失去前台时主循环暂停**，帧号不再推进而状态仍可读取。需要观察帧推进或让游戏继续运行时，先用 `focus` 置前；实测最小化状态下帧号几乎不动，置前后 6 秒推进约 260 帧。

## CLI 行为与限制

使用显式 `--help`、`--list-commands` 或 `--name`。无参数运行会进入默认 easy-setup，其中包含 DLL 注入。`--name` 在发送前建立客户端连接，连接或发送失败时在 stderr 输出原因并返回退出码 1；`--list-commands` 成功仍返回 1，`--help` 返回 0。判定请求结果以退出码和 stderr 为准，stdout 可能包含 websocketpp 的连接日志。

无服务时的实际结果为退出码 1、stderr `failed to send command: failed to open connection, state=4`，并可能伴随连接未建立时的 `failed to close gracefully` 告警。该路径的启动调用与退出码是本仓库对上游 CLI 的本地修改，登记见[来源清单](../vendor/ra2yrcpp/SOURCES.json)。

对活动对局的实际结果：`GetSystemState` 返回 `state.directory`（即实验目录）和两条连接；`GetGameState` 在 `stage` 为 `STAGE_INGAME` 时返回 `currentFrame`、`objects`、`houses` 等，其中恰有一个 house 的 `currentPlayer` 为真。地图加载期间 `state` 为空，应以 `stage` 判断是否进入对局。

## 实验性逐 House 接管命令

构建产物包含一个默认不注册的实验命令 `ra2yrproto.commands.ExperimentalHouseControl`。只有进程环境中存在 `RA2YRCPP_EXPERIMENTAL_HOUSE_CONTROL=1` 时才注册，正常启动的游戏不暴露该命令；它不属于常规 Python API 与 MCP 工具。

生产命令 `ra2yrproto.commands.ProductionControl` 与可建造查询 `ra2yrproto.commands.ListBuildable` 一样总是注册，供 [EnginePort](interfaces/engineport.md) 的生产与放置命令使用；它只作用于本机玩家的产线。

命令有四个动作：`INSPECT` 只读；`ACQUIRE` 记录原值并关闭目标 House 的原生 AI 决策标志；`RELEASE_UNIT` 让一个单位脱离所属队伍并标记为不可招募；`RESTORE` 恢复仍可恢复的原值。目标 House 必须非当前玩家、非人类控制、未战败且不是多玩家被动方；`ACQUIRE` 会拒绝在该 House 已持有租约时重复获取，以免覆盖原始快照。`RELEASE_UNIT` 与 `RESTORE` 必须提供匹配的租约和 House 唯一标识，身份不符时拒绝写入。

`ACQUIRE` 只关闭 `Production`、`AutocreateAllowed`、`AITriggersActive`、`AutoBaseBuilding`、`IQLevel` 与 `IQLevel2`，不修改 `IsHumanPlayer`、`IsInPlayerControl` 或全局 `HouseClass::CurrentPlayer`。这些标志不等同于“停用全部原生 AI”：已存在的队伍、脚本游标、单位任务与自主行为仍可能运行。返回结果同时给出引擎全局玩家指针，用于确认接管没有切换当前玩家。

`RELEASE_UNIT` 只在队伍成员数大于 1、单位属于目标 House 且成员链一致时执行。脱离操作本身不可逆，返回的 `requires_restart` 为真表示队伍关系无法恢复；`RESTORE` 只能恢复策略字段和可寻址单位的招募标志，完整回退需要重开一局。

## 故障排查

- `GetGameState` 返回空 `state`：地图还没加载完，等待 `stage` 变为 `STAGE_INGAME` 后重试。
- 帧号不推进：游戏窗口不在前台，主循环暂停；先用 `run_game.py focus` 置前。
- `ra2yrcpp.log` 出现大量 `unknown TypeClass: 18`：解析器未处理 `AbstractType::IsotileType`，属常态噪声，不影响其他类型。
- 实验目录出现清单外文件：游戏自身写出的 `ra2yrcpp.log`、`DDrawCompat-*.log` 和崩溃报告；`--update` 会列出但不处理它们。
- 删除 `/mnt/d` 下的实验目录后仍报存在或无法删除：WSL 对 drvfs 的目录缓存不一致，从 WSL 侧删除，必要时 `wsl --shutdown` 后重试，不要用 Windows 资源管理器删。

## 文件职责

- [来源清单](../vendor/ra2yrcpp/SOURCES.json)与[来源校验入口](../scripts/vendor_sources.py)：第三方来源、许可、原始文件记录和本地差异校验。
- [构建入口](../scripts/build_engine.py)：固定源码检查、构建和产物检查。
- [准备入口](../scripts/prepare_game.py)：外部输入检查、游戏目录制备与就地更新。
- [进程运行时](../src/ra2yr_agent/runtime/manager.py)：实验目录的启动、状态查询、窗口置前与进程清理，并提供 MCP 生命周期工具。
- [运行入口](../scripts/run_game.py)：上述能力的命令行封装。
- [配置示例](../config/game-runtime.example.json)：运行环境的字段定义。
- [构建测试](../tests/test_build_engine.py)、[准备测试](../tests/test_prepare_game.py)和[进程测试](../tests/test_game_process.py)：离线路径保护、文件处理、基础产物校验、进程归属解析与生命周期语义。

离线检查入口见[开发说明](development.md#检查)。它们不启动游戏；程序能编译或 CLI 能显示帮助，不能代替对局状态验收。
