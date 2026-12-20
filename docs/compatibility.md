# 兼容性与支持范围

本页是部署能力的单一状态来源；README 和部署文档只做摘要并链接到这里。未列出的组合表示尚未验收，不表示必然不可用。

## 当前支持矩阵

| 项目 | 当前支持 | 验证方式 | 说明 |
| --- | --- | --- | --- |
| 游戏与显示 | Windows 10/11 上合法安装的 Steam《红色警戒 2：尤里的复仇》 | 实机 | 其他发行版、语言包和游戏版本未验收 |
| MCP 与运行脚本 | WSL2＋Windows 互操作 | 离线测试、实机 | Windows 原生运行时仍在验收中 |
| Python | 3.11 及以上 | 仓库离线测试 | 当前开发环境使用 3.14；其他小版本未逐一验收 |
| 构建工具 | Linux/WSL 中的 CMake、make、MinGW i686、protoc 3.21.12、目标 zlib 与 MinGW runtime | `doctor --stage build` | protobuf 从 vendor 构建；首次 CMake 配置可能联网获取 GoogleTest |
| Windows Python | 可从 WSL 调用的 Windows Python，用于运行 loader patch 工具 | `doctor --stage prepare`、`prepare` | patch 工具需要 `iced_x86`；仓库未固定该包版本 |
| spawner | CnCNet `yr-patches.zip`，SHA-256 固定 | `doctor --stage prepare`、`prepare` | 上游使用浮动 `latest`，归档变化时需要匹配固定哈希 |
| 外部输入 | 游戏本体、地图、spawner、Windows Python 由使用者提供 | `doctor --stage prepare` | 目录与获取方式见[外部输入与目录契约](runtime/inputs.md) |
| 地图 | 含 `[Map]` 和 `[Basic]` 的已解包纯 INI 地图 | `doctor --stage prepare`、`prepare` | `.mmx`、`.yro` 等容器不能直接使用 |
| DSH | `0.3.0-rc.4`、commit `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`、Node `24.24.0`、pnpm `11.28.5` 的构建与离线测试组合 | 插件构建、类型检查、Node 测试（191 个） | 插件 `package.json` 声明 `engines.dsh` 为 `>=0.3.0-rc.4 <0.3.0-rc.5`；不是 Host、GUI 或游戏兼容验收，也不是最低版本承诺 |
| 在线对战 | 不支持 | — | 修改版 spawner 不能用于 CnCNet 在线对局 |
| 预构建 release | tag 构建的 Windows zip，含引擎与显示产物 | `artifacts verify`、`doctor --stage artifacts` | 通过源码 checkout 安装；原生 Windows 的安装与 artifacts 校验已验收，游戏准备仍待验收 |

## 网络前提

WSL 中的 Python 按 `127.0.0.1` 连接 Windows 上运行的游戏服务。WSL 网络模式必须能把该回环地址转发到 Windows；mirrored networking 是已知可用方式之一，默认 NAT 模式通常不可达。连接被拒绝时先确认这一点，再检查端口和游戏进程。

## 已知限制

- 游戏 `gamemd.exe` 的版本和哈希尚未校验；Steam 更新后可能需要重新验收。
- 目录池、多席位和端口互指已实现，但每个席位都需要独立准备目录和唯一端口。
- MIX 资源通过硬链接共享，游戏源和目标必须在同一文件系统；修改实验目录中的 MIX 会影响源安装。
- release 的 `libra2yrcpp.dll` 由 GPL-3.0 的 ra2yrcpp 与未声明许可的 YRpp 构建，YRpp 再分发授权仍未确认。
- 实验能力和逐 House 接管命令不属于稳定 MCP API。
- DSH 插件通过 `package.json` 的 `engines.dsh`（`>=0.3.0-rc.4 <0.3.0-rc.5`）只放行本次验收的 `0.3.0-rc.4` 预发行版本；该范围不是其他版本的兼容承诺，也无法表达同版本号下不同的 commit。部署时仍需记录实际 commit、未提交修改及 Node／pnpm 版本并重新验收。
- 日志、诊断包和配置可能包含本机路径，分享前需要人工检查。
