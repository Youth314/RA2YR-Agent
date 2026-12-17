# 构建与准备游戏目录

## 组成与来源

使用 Steam 游戏资源、独立 CnCNet spawner、启动时加载的 ra2yrcpp DLL，以及由 vendored 源码构建的 cnc-ddraw 显示 DLL。实验程序与可变文件位于独立目录，Steam 安装作为资源输入。输入获取、校验与目录边界见[外部输入与目录契约](inputs.md)。

[ra2yrcpp 源码快照](../../vendor/ra2yrcpp/) 包含官方基线 `ee215f5a01f709c52b1fe4dd333d16cbe5d5f146` 及 10 个递归依赖，共 5337 个上游文件，约 62.6 MiB。普通 clone 即包含这些源码，无需递归初始化 submodule。快照保留原文件字节和执行位；上游 `.gitignore`、`.gitmodules` 添加 `.upstream` 后缀，仅供参考。

组件 URL、固定提交、许可证、逐文件原始哈希与模式及 `local_changes` 声明统一维护在[来源清单](../../vendor/ra2yrcpp/SOURCES.json)。[来源校验入口](../../scripts/vendor_sources.py)校验来源声明、实际文件及本项目维护的差异。独立 fork 目录仅供参考，不作为构建输入。

ra2yrcpp 主库按 GPL 管理，依赖分别遵循其自身许可；根 MIT 仅适用于本项目自有部分。固定提交的 YRpp 未找到明确授权，来源清单标记为 `not-found` / `unverified`；本地导入已在知悉该状态后确认，对外分发前仍须确认授权，不视为受 MIT 或 GPL 覆盖。

[cnc-ddraw](../../vendor/cnc-ddraw/) 保存 v7.1.0.0 源码快照（上游提交 `541b5de218ec3fbd6ea91e606ebfadc07c1786b0`），逐文件哈希与许可证记录在[来源清单](../../vendor/cnc-ddraw/SOURCES.json)。本项目只保留一处维护补丁：`src/dd.c` 在 `singlecpu=false` 时不再重置进程掩码，原因记录在同一清单的 `local_changes` 里。显示 DLL 由本地构建，不部署上游 release 二进制；升级 cnc-ddraw 时需同步该补丁。

ra2yrcpp 的 DLL、官方 CLI 和 addscn 从同一源码构建。spawner 使用经 SHA-256 校验的外部归档，文件取自 `release/cncnet/`；归档版本识别依赖哈希，而非可漂移的 latest 标签。

## 构建

使用预构建产物时不需要本节工具链，按[免构建 release 部署](release.md)安装即可。

在 WSL 中运行，使用 CMake、make、MinGW i686、protoc 3.21.12 及对应 Windows 32 位 protobuf/zlib 库。Windows 运行程序通过现有 PowerShell 和 Python 调用。

从仓库根目录构建引擎：

```bash
python3 scripts/build_engine.py --jobs 4
```

显示 DLL 单独构建，产物写入同一 artifacts 目录：

```bash
python3 scripts/build_ddraw.py --jobs 4
```

[cnc-ddraw 构建入口](../../scripts/build_ddraw.py)把 vendor 源码复制到 `build/ddraw/` 后构建，避免 Makefile 的中间文件改动快照；它校验源码指纹在构建前后一致，并写入 `artifacts/ddraw-manifest.json`（编译器、上游版本、本地补丁、源码指纹与 DLL 哈希）。准备脚本只部署清单校验通过的 DLL，缺失或与当前 vendor 源码不符时拒绝准备。

[构建入口](../../scripts/build_engine.py)从 vendor 快照构建目标静态 protobuf，再构建 DLL、CLI、addscn。原生 protoc 与目标库分别处理。为避免重复 VERSIONINFO，脚本只从输出目录中的 libwinpthread.a 副本移除 version.o；系统库保持原样。上游 CMake 即使关闭 tests 仍会获取独立固定的 GoogleTest，因此 vendor 快照不等于完全离线构建，首次配置可能联网。

默认输出在 `build/game-runtime/`，日志记录命令与编译输出，`artifacts/manifest.json` 记录版本、实际源码指纹、本仓库 revision/dirty、工具链、架构、导入依赖和文件哈希。

构建入口默认要求新目录，已有产物保留，此时用 `--build-dir` 指定另一个输出目录：

```bash
python3 scripts/build_engine.py --build-dir build/game-runtime-new --jobs 4
```

对已配置过的目录做增量重建时加 `--reuse`，该模式要求目录中已有引擎配置，会复用已获取的 GoogleTest 并覆盖目录中的产物：

```bash
python3 scripts/build_engine.py --build-dir build/game-runtime --reuse --jobs 4
```

构建目录保持唯一：`build/game-runtime` 是规范构建，`--build-dir` 指定的其他目录只用于临时验收，结束后删除。`python3 scripts/check_build_current.py` 校验引擎与 ddraw 产物是否对应当前 vendor 源码；不一致时按上面的命令重建。

## 准备游戏目录

参照[配置示例](../../config/game-runtime.example.json)填写 `config/game-runtime.local.json`；该个人配置被 Git 忽略。

| 字段 | 含义 |
|---|---|
| `source_dir` | Steam 游戏安装目录，使用当前平台的绝对路径 |
| `target_dir` | 实验目录，使用当前平台的绝对路径 |
| `spawner_archive` | 已核验的 yr-patches.zip，使用当前平台的绝对路径 |
| `map_file` | 已解包的纯 INI 地图，使用当前平台的绝对路径 |
| `maps_dir` | 可选地图选择目录，当前平台的绝对路径；省略或留空不启用列表，详见[设置页地图选择](../../harness-plugins/dsh/dsh-ra2yr-agent/README.md#地图选择) |
| `artifacts_dir` | 含构建清单和程序的产物目录，使用当前平台的绝对路径 |
| `windows_python` | 运行上游 patch 工具的 Windows Python 程序路径 |
| `port` | 可选；单目录形态是本实例服务端口，目录池形态是**基址**（席位 `i` 用 `port + i`），显式 `instances` 可为每项单独指定。省略为 14521 |
| `seat` | 可选，**仅单目录形态**：本目录扮演 `spawn.players` 里的第几个 agent 槽位（从 0 起）。目录池与显式列表按位置推导，顶层 `seat` 被忽略 |
| `instances` | 可选，显式列出每个 agent 槽位的目录；与 `target_dir`、`instances_root` 三选一 |
| `instances_root` | 可选，目录池根路径：席位 `i` 使用 `<root>/inst-<i+1>`；与上面两项三选一 |
| `display` | 可选显示配置，省略时沿用安装目录显示方案；窗口化见[显示配置](display.md#窗口化与回退) |
| `cpu_affinity` | 可选，进程按席位绑核的开关与核列表：`{"enabled": false}` 关闭，`{"cores": [0, 2]}` 显式指定逻辑核；省略时按席位与物理核拓扑自动分配，见[CPU 亲和性](game-process.md#cpu-亲和性) |

`source_dir`、`spawner_archive`、`map_file`、`artifacts_dir` 和 `windows_python` 必须是非空字符串；其中四项须为当前平台的绝对路径（WSL 下通常是 `/mnt/<盘符>/...`）。`target_dir`、`instances`、`instances_root` 三选一：单目录形态必须写 `target_dir`，后两者描述整场对局。`display`、`spawn`、`cpu_affinity` 可省略；`display` 沿用安装目录显示方案，`spawn` 使用下表中的默认值生成 `spawn.ini`。`maps_dir` 只用于设置页浏览，不参与游戏文件生成；实际地图始终由 `map_file` 决定。

单目录形态下，`port` 与 `seat` 让同一份对局描述可以准备出多个目录：每个目录用 `seat` 选择自己扮演的真人槽位，准备脚本据此写出自己的 `[Settings]` 与指向其他席位的 `[OtherN]` 段。同机多实例时每个目录的 `port` 与各席位的 UDP 端口都必须互不重复。目录池与显式列表则由位置和基址推导这两项。

地图 .mmx/.yro 是容器，不能直接当作 `map_file`。准备入口复制所提供的解包地图并记录来源和哈希。

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json
```

[准备入口](../../scripts/prepare_game.py)默认要求新目标且不与源目标重叠，在新目录中完成资源链接、程序部署、loader 生成和配置写入。失败时保留部分目录供检查，重新执行前需选择新目标或明确处理旧目录。

已准备的目录改用 `--update` 就地刷新：先按清单校验现有内容，硬链接查是否仍指向源文件、普通文件查哈希，被修改即拒绝；`RA2MD.INI` 由游戏自己改写，未启用窗口化时不参与整文件校验，窗口化受管字段的边界见[显示配置](display.md#窗口化与回退)。再只替换变化项并重算清单；缺失项会重建，清单外的文件只报告不动。新增显示文件若已存在但未在旧清单登记，会拒绝接管而非覆盖。创建或更新前必须成功核对 Windows 进程，若目标 launcher 正在运行或进程路径无法确认则拒绝部署，不自动关闭游戏。更新失败可能保留部分变更，不能当成事务回滚。

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json --update
```

### 耗时输出与摘要复用

准备脚本在阶段开始时立即输出 `Progress: <阶段>=running`，结束时输出 `Progress: <阶段>=succeeded` 或 `Progress: <阶段>=failed`，供设置页展示实际步骤；同时保留 `Timing: <阶段>=<毫秒> ms`，失败阶段也会输出已消耗的时间，不代表该阶段成功。`inputs` 为输入加载与校验，其中包含 `vendor` 和 `scan_resources` 两个子阶段；其余阶段为 `verify`（完整更新校验，局部更新跳过）、`display`（显示计划）、`process_check`（Windows 进程检查）、`deploy`（文件比较与部署）、`record`（记录清单）。命令行另输出 `total` 总耗时；父阶段和子阶段不能重复相加。设置页准备任务的输出也会显示这些计时。

资源发现先筛选 MIX 文件名，再读取文件类型，减少 Windows 挂载目录查询。完整更新仍逐项校验清单；同一次准备内，已经读取验证的文件摘要可以在输入校验、目标校验和写入比较间复用，命中前检查文件身份、大小、修改时间与状态变化时间，写入与 loader 日志生成会使对应摘要失效。摘要不跨次保存，也不直接取自旧清单；MIX 仍检查硬链接身份，不读取整份资源计算哈希。

复制时同时计算实际复制字节的摘要；若与已校验的源摘要不一致则拒绝发布替换，避免把旧源摘要记到新文件上。元数据仅用于本次调用内的失效检测，不提供并发修改快照；准备期间不要在其他程序中修改源文件或目标文件。失败仍可能留下先前已完成的更新，不提供整目录事务回滚。

| 实验目录内容 | 用途与管理方式 |
|---|---|
| `*.mix` | 图像、音效、规则等静态资源，硬链接到 Steam 安装 |
| `BINKW32.DLL`、`Blowfish.dll` | 游戏运行依赖，独立复制 |
| `ddraw.dll` | source 方案从安装复制；cnc-ddraw 方案使用 `vendor/cnc-ddraw` 的补丁构建，构建清单记录来源与哈希 |
| `RA2MD.INI` | 实验目录独立保存的游戏设置：首次准备从安装目录复制，之后更新保留游戏写入的内容；窗口化时只管理指定 Video 键 |
| `DDrawCompat.ini` | source 显示方案从安装复制的配置；切换到 cnc-ddraw 后保留但不生效 |
| `ddraw.ini`、`cnc-ddraw.LICENSE` | 窗口化配置及上游 MIT 许可；只在选择 cnc-ddraw 时部署 |
| `gamemd-spawn.exe`、`cncnet5.dll` | 固定指纹归档中的非 hardened spawner |
| `gamemd-spawn-ra2yrcpp.exe` | 上游 patch 工具生成的启动程序，并跳过应用单实例互斥 |
| `libra2yrcpp.dll` | 游戏进程内的 hooks、状态读取与 WebSocket 服务 |
| `ra2yrcppcli.exe`、`addscn.exe` | 官方 CLI 与 loader 制备工具 |
| `spawnmap.ini`、`spawn.ini` | 测试地图及对局配置；玩家数、资金等可由配置文件指定 |
| `ra2yrcpp.json` | 探针配置，仅允许本机连接，端口来自配置的 `port` |
| `instance.json` | 实例自述：`schema`、`seat`、`name`、`port`、`udp_port`、`seats`、`player_count`、`match_info`（对局外可读的生效选项、全部参与者和地图摘要）；对局注册读这个文件，`game_python.match_info()` 读取该字段，开赛前的一致性校验还会比对 `spawn.ini`、`spawnmap.ini` 与 `libra2yrcpp.dll` |
| `_setup/` | 所用上游 patch 脚本、补丁输入与执行日志 |
| `game-runtime-manifest.json` | 文件角色、链接/复制/生成方式、来源与哈希清单；设置页通过 `--prepare-state` 传入的输入指纹与分段摘要也记在这里 |

硬链接共享底层内容，修改实验目录中的 MIX 也会修改原安装。准备入口只链接并读取这些资源；编辑资源时应先用独立复制件替代。程序、配置、地图和日志均与原安装分离。MIX 链接要求源目标位于同一文件系统。

### 对局配置

`spawn.ini` 由准备脚本生成，**不要手工修改**：手改会让下次 `--update` 判定文件被外部改动。要调整对局条件，在运行配置里加 `spawn` 节，然后重新执行 `--update`：


只改了 `spawn` 时，可用 `--update --only spawn.ini,ra2yrcpp.json,instance.json` 只重写对局配置与实例自述；生效选项、席位名或人数等准备信息变化都会改变 `instance.json`，因此必须把它带上。设置页在确认其他准备输入未变后自动选择该范围。它跳过整目录校验与拷贝，把其余记录原样保留，但仍校验准备输入与游戏进程。`--only` 接受 `spawn.ini`、`ra2yrcpp.json` 与 `instance.json`；后两者记录服务端口，指定任意一个都会同时重写两个，避免进程探测与工具连接指向不同端口。局部更新会先按当前配置重算地图、显示与未被点名的生成文件，只要与清单不一致就拒绝并提示改用完整 `--update`——换了地图、改了显示或人数都会走到这条路径；启动器与 `_setup` 的变更同样只能完整更新。局部更新不会把未部署的配置写成已生效，记录中的源码与显示身份沿用上次完整更新的结果。

```json
"spawn": {
  "ai_players": 0,
  "credits": 20000,
  "game_speed": 2,
  "unit_count": 10,
  "tech_level": 10
}
```

| 键 | 范围 | 默认 | 用途 |
| --- | --- | --- | --- |
| `name` | 1–39 字符，单行 | `Agent` | 玩家名 |
| `color` | 0–8 | 1 | 大厅颜色槽位，见下表；8 是特殊/随机 |
| `ai_players` | 0–7 | 1 | 电脑对手数量；0 表示只有本机玩家，适合安静地验证操作 |
| `ai_difficulty` | 0–2 | 1 | 电脑难度档位：0 困难，1 普通，2 简单 |
| `credits` | 5000–30000 | 10000 | 起始资金 |
| `game_speed` | 0–6 | 1 | spawn.ini 原始游戏速度档位，**数值越大越慢**；0 最快。`match_info` 中转换为玩家口径 0–6、越大越快，原值在 `game_speed_raw` |
| `unit_count` | 0–10 | 10 | 开局除基地车外赠送的小队总人数；由该国基础步兵与坦克组成（盟军 GI+灰熊、苏军动员兵+犀牛坦克、尤里：尤里新兵+狂风坦克），两类单位的具体比例未确认 |
| `tech_level` | 0–10 | 10 | 科技等级上限 |
| `seed` | 0–2147483647 | 1 | 随机种子；固定后的完整复现范围未确认 |
| `short_game` | 布尔 | `true` | 所有建筑被摧毁即判负；不包含驻军的中立建筑、已占领的科技建筑等，具体范围未完全确认 |
| `bases` | 布尔 | `true` | 开局基地车是否预先展开；具体 `true`/`false` 表现待实机确认 |
| `mcv_redeploy` | 布尔 | `true` | 基地展开后是否可收起为基地车；开启时选中基地并下达移动命令会收起为基地车 |
| `build_off_ally` | 布尔 | `true` | 允许在盟友建筑旁建造 |
| `crates` | 布尔 | `false` | 地图上是否生成箱子 |
| `multi_engineer` | 布尔 | `true` | 特殊工程师机制：关闭时单个工程师即可立即占领敌建筑；开启时工程师进入只使建筑掉血，需要多个工程师才能占领；具体细节未确认 |
| `superweapons` | 布尔 | `true` | 是否启用六种阵营可建造超武（铁幕、核弹、超时空、闪电风暴、基因突变器、心灵控制器）；伞兵、电力护盾等支援技能不在此列 |
| `harvester_truce` | 布尔 | `false` | 疑似已废弃；原始意图是开启后电脑 AI 不自动攻击矿车，不代表矿车无敌；当前是否生效未确认 |
| `bridge_destroy` | 布尔 | `true` | 桥梁是否可被摧毁 |
| `allies_allowed` | 布尔 | `false` | 是否允许更改结盟；关闭时既不能结盟，也不能解除已有结盟 |

### 玩家槽位

`spawn.players` 描述每个座位，最多 8 个，至少要有一个 agent。一个 agent 就是一个真人玩家；同机多实例联机时每个目录用 `seat` 指向自己的那个 agent：

```json
"spawn": {
  "players": [
    { "type": "agent",    "country": 1, "color": 0, "team": 1, "start": 0 },
    { "type": "computer", "country": 8, "color": 1, "team": 2, "start": 1, "difficulty": 0 },
    { "type": "empty" }
  ]
}
```

| 字段 | 范围 | 说明 |
| --- | --- | --- |
| `type` | `agent` / `computer` / `empty` | agent 是真人席位，可以多个；空槽位不占槽位号 |
| `name` | 1–39 字符、单行 | 真人席位显示名，写进 `[Settings] Name` 与其他实例的 `[OtherN] Name`；省略时按席位命名为 `Player1`、`Player2`…（单席位沿用 `spawn.name`） |
| `udp_port` | 1–65535 | 该席位的 UDP 监听端口；省略时按 1234 + 席位序号，非空之间不能重复 |
| `country` | 0–9 | 地图 `[Houses]` 顺序：美国、韩国、法国、德国、英国、利比亚、伊拉克、古巴、俄罗斯、尤里 |
| `color` | 0–7 | 大厅颜色；非空槽位之间不能重复 |
| `team` | 0–4 | 0 表示不组队；同队成员互相写入 `[MultiN_Alliances]` |
| `start` | 地图出生点 | 地图实际定义的 waypoint 序号；非空槽位之间不能重复。地图声明了 waypoint 时，`start` 必须存在于其中，否则准备失败 |
| `difficulty` | 0–2 | 只对 computer 有意义：0 困难，1 普通，2 简单 |

字段、默认值、范围与槽位词汇只在一处声明：[`src/ra2yr_agent/spawn_schema.py`](../../src/ra2yr_agent/spawn_schema.py)。设置页与宿主校验读的是由 `scripts/gen_spawn_fields.py` 生成的 `spawn-fields.generated.ts`，改完 schema 后运行该脚本并提交结果（`tests/test_spawn_fields.py` 会在生成物过期时失败）。完整同步步骤见[配置链路](config-chain.md)。

槽位号按顺序分配：第一个 agent 是 `Multi1`，其余 agent 顺延，电脑再接在后面，空槽位不占号。多个 agent 时，每个目录还按自己 `seat` 之外的其他 agent 顺序写出 `[Other1]`、`[Other2]`……，内容是本机回环地址与对方的 `udp_port`；两端互指即可组成一局。给出 `players` 时，`color`、`ai_players`、`ai_difficulty` 三个扁平字段不再参与渲染，设置页保存槽位表时会把它们移除；没有 `players` 的老配置仍按这三个字段合成同样的槽位。

### 同机多实例

一场多人对局里每个席位需要一个独立目录。席位数由 `spawn.players` 中 `agent` 的个数决定，因此**一份配置可以描述整局**。推荐用目录池：只写根路径，席位与目录按位置对应。

```json
"instances_root": "/mnt/d/Games/ra2yr-instances",
"spawn": {
  "players": [
    { "type": "agent", "name": "Alpha", "country": 0, "color": 0, "start": 0 },
    { "type": "agent", "name": "Beta",  "country": 1, "color": 1, "start": 1 }
  ]
}
```

席位 `i` 固定使用 `<instances_root>/inst-<i+1>`，准备脚本按 agent 数量创建或更新这几个目录，**其余目录一律不碰**。人数增减只影响对应的那几行；改完重新准备即可。目录之间没有固定身份，玩家名由配置写进各自目录。

准备会按目录并行执行，默认每个目录一个任务，可用 `--jobs` 限制并发：

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json --jobs 2
```

各目录的临时文件、清单与启动器补丁都在各自目录内，共享输入只读，因此并行互不冲突；磁盘较慢时可以调低并发。

也可以显式列出目录，或只描述一个目录：

```json
"map_file": "/mnt/d/Games/maps/duel.mmx",
"spawn": {
  "players": [
    { "type": "agent", "name": "Alpha", "country": 0, "color": 0, "start": 0, "udp_port": 1234 },
    { "type": "agent", "name": "Beta",  "country": 1, "color": 1, "start": 1, "udp_port": 1235 }
  ]
},
"instances": [
  { "target_dir": "/mnt/d/Games/ra2yr-instances/inst-a" },
  { "target_dir": "/mnt/d/Games/ra2yr-instances/inst-b", "port": 14522 }
]
```

- `instances` 与 `target_dir` 二选一；给出 `instances` 时不再需要顶层 `seat`，席位由列表顺序决定；
- `instances` 的条目数必须等于 agent 槽位数，目录必须绝对路径且互不重复；
- 服务端口省略时按基端口（`port`，默认 14521）加席位序号递增，也可逐条覆盖；
- 每个目录准备时只改 `target_dir`、`seat` 与 `port`，其余字段完全相同，生成的 `spawn.ini` 才互指。

```bash
python3 scripts/prepare_game.py --config config/game-runtime.local.json
```

一次调用准备或更新 `instances` 里的所有目录；`--update` 同样遍历。准备完成后各目录共享同一份硬链接资源，每个目录新增的独占空间约为几十 MB。

不想用目录池时也可以显式列出目录，或按单目录配置逐个准备：单目录形态下每个目录写自己的 `target_dir`、`seat`（0、1……）和 `port`，其余字段保持一致。目录池与显式列表会按位置推导 `seat` 和 `port`（后者以 `port` 为基址），此时顶层的 `seat` 被忽略；设置页只编辑目录池，旧形态会以一条转换提示出现（按钮位于高级配置里的「席位目录」）。

同机启动前确认：两端 `spawn.ini` 的 `[Settings] Port` 与对方 `[OtherN] Port` 互相一致；`Protocol` 与 `Seed` 相同；不要写 `[Tunnel]`；未使用的 `[OtherN]` 段整段删除，留空会被当作一名人类玩家。准备完成后可用 `python3 scripts/verify_match.py --config <配置>` 一次性核对各席的地图、引擎、共享对局参数与端口互指；`start_match` 启动前也会做同样的检查，不一致时拒绝起局。准备脚本生成的启动器已经跳过应用单实例互斥，因此同机可以同时运行多个实例。

准备脚本另外按 CnCNet 客户端的写法补全 `[Settings]` 里恒写的键（`PlayerCount`、`SidebarHack`、`ReconnectTimeout`、`Protocol`、`FrameSendRate`、`AINamesByDifficulty`、`Observer.ShowAIOnSidebar`、`SpecialHouseIsAlly`、`DefeatedBecomesObserver`），并为每个非空槽位写 `[HouseHandicaps]`、`[HouseCountries]`、`[HouseColors]` 与 `[SpawnLocations]`。这些段落决定电脑玩家能否出现在对局里，手工删掉会让 AI 消失。

布尔值必须写成 JSON 的 `true` / `false`。出生程序会识别 `True`/`False`、`Yes`/`No`、`T`/`F` 和 `1`/`0`，但写成 `"Off"` 之类的字符串会被静默忽略并退回默认值，因此这里直接拒绝。

`color` 的取值对应大厅颜色槽位。0–7 的名称与引擎配色方案索引来自两处互相印证的资料：ModEnc 的 `[Colors]` 条目给出多人颜色 ID 与名称，仓库内 `vendor/ra2yrcpp/3rdparty/YRpp/ColorScheme.h` 给出同一批颜色在引擎配色表中的下标（也就是结算画面 `color_scheme` 报出的数值，两者编号不同）。

| `Color=` | 名称 | 配色方案索引 |
|---|---|---|
| 0 | 金黄 | 3 |
| 1 | 深红 | 11 |
| 2 | 深蓝 | 21 |
| 3 | 深绿 | 29 |
| 4 | 橙色 | 13 |
| 5 | 深天蓝 | 25 |
| 6 | 紫色 | 17 |
| 7 | 品红 | 15 |
| 8 | 随机/特殊 | — |

`ColorScheme.h` 能对上 0–4、6、7 的索引；5 号（深天蓝，25）仅来自 ModEnc 资料，仓库内枚举未列出，待实机或外部资料复核。

每个颜色的实际 RGB 定义在 `rulesmd.ini` 的 `[Colors]` 段里，该文件位于游戏的 MIX 归档内，当前没有读取手段，因此界面只显示名称、不显示色块；等到能从归档里读出数值或在对局中实测后再补预览。

`fog_of_war` 暂不开放：当前观测只处理未探索区域，不处理战争迷雾，开启后雾中的敌方单位会被观测到。

省略整个 `spawn` 节时使用默认值。未知键或越界值会让准备直接失败，不会写出一个引擎无法启动的配置。

如果这些生成文件被手工改过，`--update` 会以 `Modified since preparation` 拒绝继续。确认改动可以丢弃后，用 `--repair-generated` 只重写本脚本自己生成的文件（`spawn.ini`、`ra2yrcpp.json`、`instance.json`、`ddraw.ini`、启动器，以及 `_setup` 下的补丁日志）；从安装目录复制或硬链接的文件、窗口化时受管的 `RA2MD.INI` Video 键仍受保护，这个开关不是绕过它们的手段：

```bash
python3 scripts/prepare_game.py --update --repair-generated
```

从游戏安装目录复制的文件、硬链接和窗口化时受管的 `RA2MD.INI` Video 键仍然受保护，这个选项不会覆盖它们；未窗口化时该文件由游戏自己维护。
