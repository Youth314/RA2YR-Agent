# RA2YR-Agent

通过 MCP 把本地「红色警戒 2：尤里的复仇」游戏进程接入 AI Agent：读取战场信息、下达生产与作战命令，并在游戏事件发生时被唤醒。

## 组成

| 组件 | 作用 |
| --- | --- |
| MCP 服务 | 提供游戏工具与事件通知，可脱离 Harness 独立运行 |
| 引擎接入 | 通过仓库内的 ra2yrcpp 快照与游戏进程通信 |
| DSH 插件 | 把 MCP 服务接入 DeepSeek Harness 的完整示例 |

## 能做什么

- 观测：对局信息、己方经济、单位与建筑、可建造类型、产线状态
- 操作：生产、放置建筑、产线控制，以及单位移动、攻击、停止与部署
- 事件：建筑完成待放置、单位损失、玩家失败、低电力、产线资金暂停、建筑/矿车遭袭、建筑被毁、超武就绪/发射、对局生命周期
- 运行时：构建并准备独立游戏副本、启停进程、可选的窗口化与后台运行

## 快速开始

```bash
python3 scripts/build_engine.py --jobs 4
python3 scripts/prepare_game.py --config config/game-runtime.local.json
python3 scripts/run_mcp.py
```

前置条件与目录准备见[游戏侧运行环境](docs/runtime/README.md)，接入 Harness 见 [DSH 接入](docs/plugin/README.md)。

## 文档

- [文档入口](docs/README.md)
- [整体架构](docs/architecture.md)

## 许可

本仓库自有部分使用 MIT 许可；`vendor/` 下的第三方源码各自遵循其许可，边界见[来源清单](vendor/ra2yrcpp/SOURCES.json)。
