# 游戏侧运行环境

游戏侧运行环境由仓库源码构建产物、独立的 Windows 游戏副本和运行时进程管理组成。本文作为入口，具体步骤和限制按任务查阅下列文档。

## 文档导航

- [快速开始](quickstart.md)：从空 HOME 走通初始化、构建、准备与验收。
- [免构建 release 部署](release.md)：使用预构建 Windows 产物，跳过本机构建。
- [外部输入与目录契约](inputs.md)：游戏、地图、spawner、Python 的提供方式与目录边界。
- [故障排查](troubleshooting.md)：部署、构建、连接和 DSH 接入的高频问题。
- [首次部署与初始化](setup.md)：外部依赖、HOME 初始化、分阶段构建准备与可选 DSH 接入。
- [对战工作区](workspace.md)：每个 Agent 的长期工作区、初始化脚本、`AGENTS.md` 与 `helpers/` 约定。
- [应用目录与写入边界](storage.md)：`RA2YR_AGENT_HOME`、配置迁移、临时目录和游戏目录例外。
- [配置链路](config-chain.md)：字段声明、生成物、插件校验与游戏生效之间的同步关系。
- [结构化日志与证据采集](logging.md)：日志位置、字段关联、容量限额、只读诊断与归档。
- [多人同步验收](sync-acceptance.md)：同帧对照、单次命令、跨层阶段与 SYNC 转储的判读规则。
- [通用调试 CLI](debugging.md)：单次查询、有界采样和显式确认的写命令。
- [构建与准备游戏目录](build-and-prepare.md)：第三方来源与许可、构建前提、运行配置、准备和更新副本。
- [窗口化与回退](display.md)：cnc-ddraw 设置、尺寸选项、配置保护和回退。
- [启动、命令行与排错](operations.md)：游戏进程命令、上游 CLI 行为、故障排查和相关实现入口。
- [对局与席位生命周期接口](game-process.md)：6 个生命周期工具（`register_match`、`connect_seat`、`get_seat_keys`、`list_matches`、`start_match`、`stop_match`）与 handoff 身份的说明。
- [实验性逐 House 接管命令](../engine/experimental-house-control.md)：非标准协议的实验命令，不属于 EnginePort 或 MCP API。

首次使用时，先按[快速开始](quickstart.md)走通主路径，再用[部署指引](setup.md)核对字段和限制；支持范围见[兼容性矩阵](../compatibility.md)。构建与游戏副本细节见[构建与准备说明](build-and-prepare.md)，显示与运行细节见[显示配置](display.md)与[运行操作](operations.md)。EnginePort 的连接前提见[引擎接入](../engine/README.md)。
