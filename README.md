# RA2YR-Agent

通过 MCP 把本地「红色警戒 2：尤里的复仇」游戏进程接入 AI Agent：读取战场信息、下达生产与作战命令，并在游戏事件发生时被唤醒。

> 状态：实验性项目。当前完整路径是 **WSL＋Windows 源码构建**；预构建 release 已接入，原生 Windows 运行仍在验收中。支持范围以[兼容性矩阵](docs/compatibility.md)为准。

## 能做什么

- 观测：对局信息、己方经济、单位与建筑、可建造类型、产线状态
- 操作：生产、放置建筑、产线控制，以及单位移动、攻击、停止与部署
- 事件：建筑完成待放置、单位损失、玩家失败、低电力、产线资金暂停、建筑/矿车遭袭、建筑被毁、超武就绪/发射、对局生命周期
- 事件时间线：每个席位绑定周期把原始游戏事件写入工作区 JSONL，供按需复盘与调试
- 运行时：构建并准备独立游戏副本、启停进程、可选的窗口化与后台运行

## 不适合做什么

- 不是 CnCNet 在线对战辅助或作弊工具。准备生成的修改版 spawner 不能用于在线对局，具体边界见[补丁与分发边界](docs/runtime/setup.md#补丁与分发边界)。
- 不附带游戏本体、地图、spawner 归档或任何游戏资源；使用者需要自行合法安装游戏。
- 不是开箱即用的游戏 AI；首次部署仍需要准备游戏目录、地图和运行配置。

## 组成

| 组件 | 作用 |
| --- | --- |
| MCP 服务 | 提供游戏工具与事件通知，可脱离 Harness 独立运行 |
| 引擎接入 | 通过仓库内的 ra2yrcpp 快照与游戏进程通信 |
| DSH 插件 | 把 MCP 服务接入 DeepSeek Harness 的完整示例 |

## 安装方式

| 方式 | 适合 | 当前状态 |
| --- | --- | --- |
| WSL＋Windows 源码构建 | 完整的源码部署路径 | 可用 |
| Windows 预构建 release | 不想安装 Linux 构建工具 | 流水线已接入，产物随 tag 构建 |
| 仅接入 MCP | 已有准备目录，接到其他 MCP 客户端 | 可用，但仍需先完成构建或 release 安装与准备 |

## 快速开始（WSL＋Windows）

前置条件、工具链细节和常见失败见[部署指引](docs/runtime/setup.md)与[快速开始](docs/runtime/quickstart.md)。以下命令在仓库根目录执行：

```bash
git clone https://github.com/Youth314/RA2YR-Agent.git
cd RA2YR-Agent

DATA_HOME="$HOME/ra2yr-agent-data"
python3 scripts/setup.py --home "$DATA_HOME" init \
  --source-dir "/mnt/d/Steam/steamapps/common/Command & Conquer Red Alert II" \
  --target-dir "/mnt/d/Games/ra2yr-instance" \
  --spawner-archive "$HOME/Downloads/yr-patches.zip" \
  --map-file "$HOME/Downloads/duel.map"

python3 scripts/setup.py --home "$DATA_HOME" doctor --stage build
python3 scripts/setup.py --home "$DATA_HOME" build --component engine --jobs 4
python3 scripts/setup.py --home "$DATA_HOME" build --component ddraw --jobs 4
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage prepare
python3 scripts/setup.py --home "$DATA_HOME" prepare
python3 scripts/setup.py --home "$DATA_HOME" verify --json
```

`doctor` 只做只读检查；`build` 和 `prepare` 只在显式调用时写产物或游戏副本，不会启动游戏。`verify --json` 的 `ok` 为 `true` 表示 MCP 握手和工具发现已通过，不等于游戏实机验收。后续命令沿用同一 shell 中的 `DATA_HOME`。

## 免构建安装

下载对应版本的 `ra2yr-agent-0.1.0-win32.zip` 和源码 checkout 后，先按上一节完成 `init`，再用 release 产物代替本机构建：

```bash
DATA_HOME="$HOME/ra2yr-agent-data"
python3 scripts/setup.py --home "$DATA_HOME" artifacts install \
  --archive "$HOME/Downloads/ra2yr-agent-0.1.0-win32.zip" --json
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage artifacts --json
python3 scripts/setup.py --home "$DATA_HOME" doctor --stage prepare --json
python3 scripts/setup.py --home "$DATA_HOME" prepare
```

release 不包含游戏本体、地图、spawner 或 Python，输入与目录要求见[外部输入与目录契约](docs/runtime/inputs.md)，完整步骤见[免构建 release 部署](docs/runtime/release.md)。

## 验证部署

离线验收：

```bash
python3 scripts/setup.py --home "$DATA_HOME" verify --json
```

游戏启动后做一次只读观测：

```bash
python3 scripts/setup.py --home "$DATA_HOME" run -- python3 scripts/run_game.py start
python3 scripts/setup.py --home "$DATA_HOME" verify --game --json
```

更多进程命令见[运行操作](docs/runtime/operations.md)，Agent 工作区见[Agent 工作区](docs/runtime/workspace.md)。

## 文档

- [文档入口](docs/README.md)
- [快速开始](docs/runtime/quickstart.md)
- [免构建 release 部署](docs/runtime/release.md)
- [外部输入与目录契约](docs/runtime/inputs.md)
- [兼容性与支持范围](docs/compatibility.md)
- [从零部署与初始化](docs/runtime/setup.md)
- [整体架构](docs/architecture.md)
- [MCP 服务](docs/mcp/README.md)
- [DSH 插件](docs/plugin/README.md)

## 安全与合规

- 游戏服务只应绑定本机回环地址；不要把端口暴露到局域网或公网。
- 修改版 spawner、DLL 注入和游戏进程操作会影响游戏本体；准备脚本只写独立实验目录，不修改 Steam 安装目录。
- 仓库不含游戏文件，也不授权分发游戏资源。YRpp 的再分发授权仍未确认，release 说明会显著标注该状态；再分发前仍需核对。
- 日志、配置和诊断包可能包含本机路径；提交 Issue 前先检查并清理个人信息。

## 参与贡献

贡献流程见[贡献指南](CONTRIBUTING.md)，开发环境与检查命令见[开发说明](docs/development.md)。较大改动先通过 Issue 确认范围；不要提交游戏文件、凭据、本地配置或构建产物。

## 许可

本仓库自有部分使用 MIT 许可；`vendor/` 下的第三方源码各自遵循其许可，边界见[来源清单](vendor/ra2yrcpp/SOURCES.json)与[第三方代码与许可状态](THIRD-PARTY-NOTICES.md)。
