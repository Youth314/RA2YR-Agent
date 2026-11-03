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

当前部署基线为 **WSL＋Windows**，需自行准备 Steam 游戏本体、固定指纹的 spawner 归档和已解包地图；可选 DSH 接入还需要匹配的宿主及构建依赖。先按[从零部署指引](docs/runtime/setup.md)检查前置条件，再在仓库根目录初始化应用数据目录：

```bash
python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" init
eval "$(python3 scripts/setup.py --home "$HOME/ra2yr-agent-data" env)"
python3 scripts/setup.py check --stage build
```

填写新目录中的游戏配置后，分阶段构建与准备；已有配置迁移及重试规则见[部署指引](docs/runtime/setup.md)：

```bash
python3 scripts/setup.py build --component engine --jobs 4
python3 scripts/setup.py build --component ddraw --jobs 4
python3 scripts/setup.py check --stage prepare
python3 scripts/setup.py prepare
python3 scripts/setup.py run -- python3 scripts/run_mcp.py
```

需要共享知识和自定义 Action 时，再执行 `python3 scripts/setup.py init-learning` 初始化独立学习仓库，使用方式见[学习工作区](docs/learning/README.md)。

这些步骤不会自动启动游戏。详细说明见[游戏侧运行环境](docs/runtime/README.md)，可选的宿主构建、安装及兼容性验收见 [DSH 接入](docs/plugin/README.md)。

## 文档

- [文档入口](docs/README.md)
- [整体架构](docs/architecture.md)

## 许可

本仓库自有部分使用 MIT 许可；`vendor/` 下的第三方源码各自遵循其许可，边界见[来源清单](vendor/ra2yrcpp/SOURCES.json)。
