# 按席位分配游戏进程的 CPU 核心
> 所属分支：`feat/per-seat-cpu-affinity`（实施开始时从 `main` 创建）

## 目标与完成条件

同机多实例时，每个游戏进程各自绑定在**一颗不同的逻辑核**上，并按系统实际支持的物理核数尽量分摊到不同物理核，消除多实例争抢同一核心造成的周期性卡顿，同时保留单核运行对老引擎的稳定性保护。

完成条件：

- 每个席位启动的游戏进程只允许运行在一颗逻辑核上（读数校验，不是配置推断）。
- 同一台机器上不同席位落在不同物理核；物理核不足以容纳全部席位时按确定性规则回绕，并在工具结果与日志中说明。
- 分配结果写进工具结果和结构化日志，可复查；设置失败时不静默，结果或日志给出原因。
- 对齐机制可关闭，关闭后完全不动进程掩码（保持当前行为）。
- 显示包装器不再写进程掩码：本仓库补丁构建的 `ddraw.dll` 在 `singlecpu=false` 时完全不调用 `SetProcessAffinityMask`；启动后的确认等主窗口出现再执行，覆盖游戏内 LoadSettings 的 CPU 0 写入。
- 文档说明该行为、可调参数与故障判断方式；测试覆盖分配、回退、设置路径与关闭路径。

## 现状与依据

掩码来源有两处，不是一处：

| 来源 | 位置 | 行为 |
| --- | --- | --- |
| cnc-ddraw | `ddraw.ini` 的 `[gamemd-spawn-ra2yrcpp]` 段（未写该项时继承 `[ddraw]` 默认） | `singlecpu=true` 时固定 CPU0；`singlecpu=false` 时仍会写回系统掩码（全部核心） |
| spawner | `RA2MD.INI` 的 `[Options]` 段 | `SingleProcAffinity` 默认 `true`，在 `WinMain_LoadSettings` 调用 `SetProcessAffinityMask(...,1)` |

spawner 的证据：上游 [yrpp-spawner](https://github.com/CnCNet/yrpp-spawner) 的 `Main.Config.cpp`（`SingleProcAffinity{true}` → `ApplyStaticOptions`）与 `Main.Hook.cpp`（`0x6BC0D7`）；实际 `gamemd-spawn-ra2yrcpp.exe` 的 `.p_rdata` 含 `SingleProcAffinity`、`SetProcessAffinityMask` 字符串。该调用经 `GetProcAddress` 动态解析，导入表里没有，只看导入表会漏判。

cnc-ddraw 的证据：v7.1.0.0 的 `src/dd.c`（DirectDraw 初始化，约 1821–1832 行）：

```c
if (g_config.singlecpu)
    SetProcessAffinityMask(proc, 1);
else if (GetProcessAffinityMask(proc, &proc_affinity, &system_affinity))
    SetProcessAffinityMask(proc, system_affinity);
```

也就是说 `singlecpu=false` 并不是“不写”，而是写回全核；本机 4 席实测有 2 席在服务就绪后几秒内被改回 `0xFFFFFF`，事后手工重设可稳定 20 秒以上，说明是启动期的一次性晚到写入，不是周期性重置。

本机实测拓扑（Windows `GetLogicalProcessorInformationEx`）：24 逻辑核 / 16 物理核，P 核 0–15 两两成对，E 核 16–23 单线程。偶数编号在本机恰好把前 8 席放在 P 核第一线程，但这是本机观察结果，不作为通用假设；分配改为按查询到的拓扑推导。

时序：`launch` 后轮询发现进程（≤2 秒）→ 设置掩码 → 等待服务（≤60 秒）。spawner 不只写一次：它 hook 游戏自己的 `WinMain_LoadSettings`，在 gamemd 启动过程中把进程压到 CPU 0，这个时刻可能晚于服务端口监听。**因此给 cnc-ddraw 打补丁去掉它的写入**，并在服务就绪后等主窗口出现（有界，最多 30 秒）再确认一次，主窗口产生于游戏内写入之后。

补丁构建沿用仓库既有做法：`vendor/ra2yrcpp` 用 `SOURCES.json` 记录上游组件、逐文件哈希和 41 条 `local_changes`，`build_engine.py` 固定工具链构建并记录编译器与产物哈希，`prepare_game.py` 部署构建产物。cnc-ddraw 采用同一模式，边界仅限本任务需要的亲和性补丁。

席位与日志：target 形式的进程管理器（`start_match` 每席位一个目录）只能从 `instance.json` 的 `seat` 取目标核，config 形式（`start_game`）用 config 的 `seat`，不新增字段。MCP 子进程 stderr 只被插件在内存保留、不落盘，分配结果需写进工具结果与 `observability.record`（`_FIELDS` 增加 `cpu`、`mask`）。

配置链路：新增顶层键必须同时进 `prepare_game.py` 的严格白名单与插件 `config-validate.ts` 的 `OPTIONAL_KEYS`，否则准备或设置页保存失败；插件改 TS 后需重建 `lib/` 并提交。

## 改动范围

| 位置 | 内容 |
| --- | --- |
| `src/ra2yr_agent/runtime/affinity.py`（新增） | 核分配：拓扑结果解析、按物理核排序与分摊、回退规则、`cpu_affinity` 配置校验 |
| `src/ra2yr_agent/runtime/process.py` | `logical_cpu_count()`、`cpu_topology()`（`GetLogicalProcessorInformationEx`）、`apply_affinity(pid, mask)`（设置并读回）、`read_affinity(pid)` |
| `src/ra2yr_agent/runtime/instance.py` | 复用 `instance.json` 读取（`mcp/matches.py` 的读取改为包装）；`load_config` 校验 `cpu_affinity` |
| `src/ra2yr_agent/runtime/manager.py` | 解析席位与配置；发现进程后设置，等主窗口出现后确认一次；结果增加 `affinity` |
| `src/ra2yr_agent/observability.py` | `_FIELDS` 增加 `cpu`、`mask`，记录分配事件 |
| `scripts/run_game.py` | `start` 输出亲和性结果，供手工核对 |
| `scripts/game_display.py` | `[gamemd-spawn-ra2yrcpp]` 段写 `singlecpu=false`，不写死核号；部署改用本地构建的 `ddraw.dll` |
| `vendor/cnc-ddraw/`（新增） | v7.1.0.0 源码、`src/dd.c` 本地补丁、`SOURCES.json`（与 ra2yrcpp 同格式，保留上游 LICENSE） |
| `scripts/build_ddraw.py`（新增） | MinGW 构建、PE 校验、构建清单（编译器版本、源码指纹、补丁说明、产物哈希） |
| `scripts/vendor_sources.py` | 从只校验 `vendor/ra2yrcpp` 改为遍历 `vendor/*/SOURCES.json` |
| `scripts/prepare_game.py`、`harness-plugins/dsh/dsh-ra2yr-agent/src/config-validate.ts` | `cpu_affinity` 加入白名单并校验形状；设置页不新增控件，只在配置文件里编辑，插件负责放行与校验，避免保存时丢键 |
| 测试 | 分配与回退、设置/确认/失败、关闭路径、`ddraw.ini` 渲染、补丁构建与部署链、配置校验（Python 与插件） |
| 文档 | [游戏进程](../../../docs/runtime/game-process.md)、[展示配置](../../../docs/runtime/display.md)、[准备配置](../../../docs/runtime/build-and-prepare.md)、[运行操作](../../../docs/runtime/operations.md) |

## 设计要点

- 分配：查询 Windows 拓扑，每个物理核取第一颗逻辑核；排序时 P 核（EfficiencyClass 高）在前、E 核在后，席位 *i* 取第 *i* 项；席位多于物理核时取 `i % 物理核数`，结果与日志注明回绕。
- 回退：拓扑查询失败或数据不可用时，按 `[Environment]::ProcessorCount` 得逻辑核数 *L*，取 `2i`；`2i >= L` 时回绕到 `2 * (i % max(1, L // 2))`。
- 目标掩码为 `1 << cpu`，恰好一颗核；`cpu_affinity.cores` 给出时按 `cores[i % len]` 取，不再推导。
- 发现进程后立即设置一次；服务就绪后等游戏主窗口出现（`MainWindowHandle` 非零，最多 30 秒），再读回一次，不一致就重设并再读回。主窗口晚于游戏内 LoadSettings 的 CPU 0 写入，确认后分配保持稳定，不按固定时长轮询；启动前已在运行的进程直接确认一次。
- cnc-ddraw 补丁：只删 `src/dd.c` 中 `singlecpu=false` 时的 `SetProcessAffinityMask(proc, system_affinity)`；`singlecpu=true` 分支保留但不使用，不改渲染、窗口或其他上游行为。
- 构建与来源：沿用 ra2yrcpp 的模式——固定上游源码包哈希，`local_changes` 记录补丁与原因，构建前后各校一次源码指纹，构建清单记录编译器版本与产物哈希；部署改用构建产物，不再从固定 zip 解出。
- 边界：只处理本任务需要的 cnc-ddraw；spawner、`cncnet5.dll` 与游戏自带 DLL 保持固定二进制。
- 关闭开关时不调用任何亲和性原语，也不触发拓扑查询；失败不中断启动，只上报并记一次日志。
- 不修改 `RA2MD.INI`：游戏退出会重写该文件；游戏内 LoadSettings 的 CPU 0 写入由窗口出现后的确认覆盖。

## 检查点

- [x] 单元测试覆盖分配、回退、覆盖列表、设置失败与关闭路径
- [x] 两席位读数与复核稳定
- [x] cnc-ddraw 补丁构建通过（`src/dd.c` 去掉写入，PE 与来源记录完整）
- [x] 部署链改用构建产物并更新四个已准备目录
- [x] 补丁构建与部署完成，单席位掩码稳定
- [x] 4 席实测发现游戏内 LoadSettings 的 CPU 0 写入可能晚于服务就绪，运行时改为窗口后确认
- [x] 重启 MCP 后重新对局验证窗口后确认
- [x] 多 agent 对局验收与清理
- [x] 文档同步
- [x] 计划收尾

## 验证方式

1. 单元测试覆盖分配、回退、失败路径、关闭开关，以及补丁构建脚本与 `ddraw.dll` 部署链。
2. 构建验证：`ddraw.dll` 通过 PE32 i386 校验，构建清单记录编译器、源码指纹与产物哈希；来源声明为“上游 v7.1.0.0 + 本地亲和性补丁”。
3. 手工：两席位启动后读取 `ProcessorAffinity`，确认分别为 `0x1` 与 `0x4`（或按拓扑推导值），主窗口出现后第一次读回即正确，30 秒后复读不变；窗口化渲染与原来一致。
4. 多 agent 对局：用现有 4 agent 配置经 `start_match` 起一局；对局运行中逐进程读取 `(Get-Process -Id <pid>).ProcessorAffinity`，并用 `Win32_PerfFormattedData_PerfOS_Processor` 采样各逻辑核利用率，确认每进程只有一个核、掩码互不相同且分属不同物理核、负载出现在预期核上；同时确认各席位正常进入对局、联机不中断、无新崩溃或声音问题，SYNC 对比一致。
5. 反例：把开关关闭后启动，确认运行时不再改动掩码，实际保持当前行为（spawner 的 `0x1`）。

## 验收清理

- 用 `stop_match` 并行关闭全部席位，确认进程消失、服务端口（14521 起）与 UDP 端口（1234 起）释放；有残留时记录并人工确认处理方式。
- 证据归档到 `local/evidence/<日期>/`：拓扑查询输出、各进程 `ProcessorAffinity`、逐核利用率采样、日志片段与对局截图，附 README 与 `SHA256SUMS`。
- 删除一次性测试目录、测试配置与测试 HOME；保留 `build/game-runtime`、`build/downloads`、`build/protocol-cache` 与 cnc-ddraw 源码包/构建清单。
- 检查 `git status`、临时脚本与敏感信息；实验目录中游戏自身写出的 `RA2MD.INI`、`ra2yrcpp.log`、`stats.dmp` 不算本次改动。
- 报告实际执行的检查与未验证范围。

## 风险与未决问题

- 多个对局同机并行时，相同席位号会落到同一核；本计划按"同机同一场对局"设计。
- P/E 核性能差异：席位超过 P 核数后进入 E 核，未做性能分级。
- 逻辑核超过 64（processor group）时 `.NET ProcessorAffinity` 只处理 group 0；本机 24 核不受影响。
- 单核绑定后系统仍可能调度其他进程到该核；是否需要提高游戏进程优先级待实机判断。
- 对局同步是否受"实例分布在不同核"影响，需要多 agent 对局 CRC 对比确认。
- 自建 `ddraw.dll` 与上游 release 不再逐字节一致，来源声明改为"上游基线 + 本地补丁"；升级 cnc-ddraw 时需 rebase 这一处补丁。
- 构建可复现性依赖本机 MinGW 版本，记录在构建清单里；游戏内 LoadSettings 的 CPU 0 写入仍由窗口出现后的确认覆盖（窗口最多等 30 秒）。
- 若环境中还有第三处设置亲和性，确认会报不一致，需要现场确认调用者。

## 不做什么

- 只修改 cnc-ddraw 的亲和性写入这一处，不改它的渲染、窗口或其他上游行为。
- 不重建 spawner、`cncnet5.dll` 或游戏自带 DLL。
- 不改变游戏的渲染后端、帧率上限或窗口模式。
- 不修改 `RA2MD.INI` 的 `[Options]`（游戏会重写）。
- 单席位（seat 0）落到 CPU 0，与当前行为一致。
