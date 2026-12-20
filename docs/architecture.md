# 整体架构

本项目让 Agent 通过 MCP 操作本地 RA2YR 游戏进程。游戏、引擎接入、MCP 服务、Harness 插件四层各自独立，任何一层都可以单独替换或调试。

同机多实例时，一个 MCP 服务管理多场对局：每个游戏进程是一个**席位**，一个会话控制一个席位，控制权由钥匙决定；各实例的游戏进程仍各自独立。

## 运行时数据流

```mermaid
flowchart LR
  Game["游戏进程<br/>gamemd + libra2yrcpp.dll"]
  Engine["engine_port<br/>观测与命令"]
  MCP["MCP 服务<br/>stdio JSON-RPC"]
  Plugin["DSH 插件"]
  Model["模型"]

  Game -->|"HTTP 读取 / WebSocket 命令"| Engine
  Game -->|"/events 推送"| Engine
  Engine --> MCP
  MCP -->|"tools/list, tools/call"| Plugin
  MCP -->|"notifications/message"| Plugin
  Plugin --> Model
  Model -->|"工具调用"| Plugin
```

读与写走不同通道：观测是请求/响应，命令走常驻 WebSocket 并等待游戏循环回执，事件由独立只读流推送。三者互不影响。

## 子系统

| 文档 | 职责 | 代码 |
| --- | --- | --- |
| [engine/](engine/README.md) | 与游戏进程的连接、观测刷新、事件接收 | `src/ra2yr_agent/engine_port/`、`src/ra2yr_agent/engine/` |
| [mcp/](mcp/README.md) | 传输、固定工具表、事件账本、事件时间线与 game_python 执行 | `src/ra2yr_agent/mcp/` |
| [plugin/](plugin/README.md) | 把 MCP 服务接入 Harness，投递事件 | `harness-plugins/dsh/` |
| [runtime/](runtime/README.md) | 构建、准备、启动、窗口化、进程清理 | `scripts/`、`src/ra2yr_agent/runtime/` |
| [地图图像渲染](engine/ui/map-render.md) | 地图场景、样式、Pillow 光栅化与工作区输出 | `src/ra2yr_agent/map_render/` |
| — | 游戏内原生 hook 与事件源 | `vendor/ra2yrcpp/`（固定快照，本地改动登记在 `SOURCES.json`） |

## 关键约束

- **MCP 工具面固定 11 个。** `mcp/catalog.py` 的 `LIFECYCLE_TOOLS` 提供 6 个生命周期工具，`SYSTEM_TOOLS` 提供 `game_python` 与 4 个运行控制工具（`game_python_start/read/cancel/current`）；`EnginePort` 只提供游戏能力，不产生工具，`mcp/server.py` 不手工维护工具清单。对战预设只让模型看到 `connect_seat` 和适配器发布的 `game_python`。
- **游戏操作走 `game_python`。** 模型通过每个 run 独立的隔离 worker 调用受控 `game` API 观察、下发命令、管理编组、使用 UI 原语和读取文档；同一席位可并行多个 run 与事件回调；不再发布独立的游戏操作工具。
- **游戏事件进入会话事件账本。** MCP 把原始游戏事件送入会话级事件记录，模型通过 `game_python` 的 `game.events.*` 订阅或轮询；事件本身不会自动唤醒模型。
- **工具表固定。** 没有部署级工具开关；6 个生命周期工具只处理对局、席位与目录刷新，由设置页通过 MCP 调用；对战预设只发布 `connect_seat` 与 `game_python`。
- **连接与游戏生命周期解耦。** 游戏可以重启或替换，命令通道按实例重建，观测缓存随之失效。
- **依赖按职责划分。** `mcp` 调用 `engine_port`、`runtime`、`engine` 与地图渲染服务；`engine` 与 `runtime` 互不依赖。`map_render` 的通用模型、样式和渲染器不读游戏或地图解析；Pillow 只在服务端光栅化/预览路径使用，不进入 `game_python` worker。
- **一个实例是一个席位。** 每个游戏进程是真实玩家，`CurrentPlayer` 就是该席位；需要多人时增加实例，而不是在一个进程里伪造多个玩家。
- **控制权归会话，不归连接。** 连接只依赖目录与端口；钥匙决定哪个会话控制哪个席位，换绑会让旧钥匙立即失效。

## 目录

| 路径 | 内容 |
| --- | --- |
| `src/ra2yr_agent/` | Python 包：engine、engine_port、game_api、game_commands、map_render、mcp、runtime |
| `harness-plugins/dsh/` | DSH 插件包，独立安装 |
| `scripts/` | 构建、准备、启动、文档生成等入口 |
| `vendor/ra2yrcpp/` | 固定版本的引擎源码快照与本地改动登记 |
| `tests/` | 全部离线测试，不需要游戏进程 |
| `docs/` | 本文档目录 |
| `.agents/` | 计划、Skills、临时工作区 |
