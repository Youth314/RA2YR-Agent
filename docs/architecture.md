# 整体架构

本项目让 Agent 通过 MCP 操作本地 RA2YR 游戏进程。游戏、引擎接入、MCP 服务、Harness 插件四层各自独立，任何一层都可以单独替换或调试。

同机多实例时，一个 MCP 服务管理多场对局：每个游戏进程是一个**席位**，一个会话控制一个席位，控制权由钥匙决定；各实例的游戏进程仍各自独立。

## 运行时数据流

```mermaid
flowchart LR
  Game["游戏进程<br/>gamemd + libra2yrcpp.dll"]
  Engine["engine_port<br/>观测与命令"]
  Actions["actions<br/>工具与事件处理器"]
  MCP["MCP 服务<br/>stdio JSON-RPC"]
  Plugin["DSH 插件"]
  Model["模型"]

  Game -->|"HTTP 读取 / WebSocket 命令"| Engine
  Game -->|"/events 推送"| Engine
  Engine --> Actions
  Actions --> MCP
  MCP -->|"tools/list, tools/call"| Plugin
  MCP -->|"notifications/message"| Plugin
  Plugin --> Model
  Model -->|"工具调用"| Plugin
```

读与写走不同通道：观测是请求/响应，命令走常驻 WebSocket 并等待游戏循环回执，事件由独立只读流推送。三者互不影响。

## 子系统

| 文档 | 职责 | 代码 |
| --- | --- | --- |
| [actions/](actions/README.md) | 面向模型的游戏操作工具入口：工具与事件处理器 | `src/ra2yr_agent/actions/` |
| [engine/](engine/README.md) | 与游戏进程的连接、观测刷新、事件接收 | `src/ra2yr_agent/engine_port/`、`src/ra2yr_agent/engine/` |
| [mcp/](mcp/README.md) | 传输、工具注册与分发、配置开关 | `src/ra2yr_agent/mcp/` |
| [learning/](learning/README.md) | 独立学习仓库初始化、扩展装载与开发入口 | `src/ra2yr_agent/learning/` |
| [plugin/](plugin/README.md) | 把 MCP 服务接入 Harness，投递事件 | `harness-plugins/dsh/` |
| [runtime/](runtime/README.md) | 构建、准备、启动、窗口化、进程清理 | `scripts/`、`src/ra2yr_agent/runtime/` |
| — | 游戏内原生 hook 与事件源 | `vendor/ra2yrcpp/`（固定快照，本地改动登记在 `SOURCES.json`） |

## 关键约束

- **Action 是游戏操作工具的唯一来源。** `EnginePort` 只提供游戏能力，不知道工具的存在；生命周期工具由 `mcp/catalog.py` 的 `LIFECYCLE_TOOLS` 定义，`mcp/server.py` 不手工维护工具清单。
- **游戏事件只交给 Action。** 接收层把事件分发给声明了对应事件名的处理器，是否通知模型由 Action 决定。事件本身不会唤醒模型。
- **配置只能收窄。** 部署可以关闭 Action，但不能新增；11 个生命周期工具不是 Action，始终注册，其中 `start_game`、`get_game_status`、`stop_game`、`connect_game` 在多席位对局中不适用。
- **连接与游戏生命周期解耦。** 游戏可以重启或替换，命令通道按实例重建，观测缓存随之失效。
- **依赖按职责划分。** `mcp` 组装内置及学习扩展，调用 `engine_port`、`runtime`；`actions` 与 `engine_port` 依赖 `engine`；`engine` 与 `runtime` 互不依赖。学习扩展装载在目录构建时解析保留名称，扩展本身只依赖 Action 契约和公开 EnginePort 接口。
- **一个实例是一个席位。** 每个游戏进程是真实玩家，`CurrentPlayer` 就是该席位；需要多人时增加实例，而不是在一个进程里伪造多个玩家。
- **控制权归会话，不归连接。** 连接只依赖目录与端口；钥匙决定哪个会话控制哪个席位，换绑会让旧钥匙立即失效。

## 目录

| 路径 | 内容 |
| --- | --- |
| `src/ra2yr_agent/` | Python 包：engine、engine_port、actions、mcp、runtime、learning |
| `harness-plugins/dsh/` | DSH 插件包，独立安装 |
| `scripts/` | 构建、准备、启动、文档生成等入口 |
| `vendor/ra2yrcpp/` | 固定版本的引擎源码快照与本地改动登记 |
| `tests/` | 全部离线测试，不需要游戏进程 |
| `docs/` | 本文档目录 |
| `.agents/` | 计划、Skills、临时工作区 |
