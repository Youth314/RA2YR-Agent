# DSH 接入本地 MCP

本示例通过 DSH 已有的 `@deepseek-ai/dsh-mcp-client` 启动本项目 Python stdio MCP 服务，不需要编写 DSH 插件、增加 Web 服务或修改 DSH 源码。示例配置与 MCP 服务相互独立，其他 MCP 客户端也可使用同一服务。

## 前提

- DSH 安装中可解析 `@deepseek-ai/dsh-mcp-client`；已能使用其他 MCP 服务的部署通常具备该插件。
- 本仓库可由 Python 3.11 及以上解释器运行；Python 包路径由[启动脚本](../scripts/run_mcp.py)设置，不要求先安装本项目为包。
- 读取真实游戏数据前，按[游戏侧运行环境](game-runtime.md)完成构建和准备，使 RA2YRCpp 服务可用。工具发现不要求游戏运行，也不会启动游戏；游戏未就绪时，状态工具会明确报错。

## 配置内容

[可选 DSH 配置](../examples/dsh/ra2yr.cordis.yml)是 Cordis **补丁列表**，外层 `insert` 添加一个 MCP 客户端实例，不是独立的完整 DSH 配置。将它作为 `--patch` 输入，或把其中的补丁项合并到目标 profile 的用户补丁；不要用它覆盖已有配置。

| 设置 | 作用 |
| --- | --- |
| `id: mcp-ra2yr` | DSH 配置项标识；不要在同一配置中重复插入 |
| `serverName: ra2yr` | 模型可见工具的命名空间，区别于配置项 ID |
| `transport: stdio` | DSH 管理 Python 子进程，通过 stdin/stdout 交换 MCP 消息 |
| `RA2YR_AGENT_ROOT` | 必填环境变量，指向本仓库的绝对路径；未提供时配置求值明确报错 |
| `RA2YR_PYTHON` | 可选解释器路径，例如虚拟环境内的 Python；未提供时从 DSH 的 PATH 查找 `python3` |
| `failOnStartupError: true` | 初次连接或工具发现失败时，MCP 配置项激活失败，不伪装成已接通；不意味着所有 DSH 部署都必须退出 |

`command`、`args` 不是 shell 命令行，不执行 `source`、变量展开或 shell 管道。示例的 `!!js` 表达式由 DSH Host 求值；子进程工作目录来自显式的 `cwd`，不是补丁文件所在目录，也不会随会话工作目录自动变化。

游戏连接默认使用 `127.0.0.1:14521`；可在启动 DSH 前设置 `RA2YR_HOST`、`RA2YR_PORT`、`RA2YR_TIMEOUT`，或在本机 MCP 配置的 `env` 中显式指定字符串值。绑定路径等细节见 [EnginePort 运行前提](interfaces/engineport.md#运行前提)。本服务不需要 GitHub token 或模型 API key，配置中不要复制其他 MCP 的凭据。

## 新启动一个 DSH Host

以下步骤用于有意新启动 Host，**不会更新已运行的 GUI**；已有 GUI 的原地接入见下一节。从本仓库根目录执行：

```bash
export RA2YR_AGENT_ROOT="$PWD"
export RA2YR_PYTHON="$(command -v python3)"
dsh web --patch "$RA2YR_AGENT_ROOT/examples/dsh/ra2yr.cordis.yml"
```

如果使用虚拟环境，先把 `RA2YR_PYTHON` 设置为所选解释器的绝对路径。运行前确保不会与另一个 Host 的监听端口冲突；不要为了给现有 GUI 加工具而重复启动 Web 服务。

## 接入已运行的 GUI

先确认该 Host 实际使用的 profile，不能仅凭浏览器 URL 推断。DSH 的 profile 用户补丁位于 `$DSH_HOME/profiles/<name>/cordis.patch.yml`；将示例的 `insert` 补丁项**合并**进去，保留其他用户配置。通常只配置游戏使用的 profile，不写入会影响机器上所有 profile 的 `$DSH_HOME/cordis.patch.yml`。

正在运行的 Host 不会获得另一个终端后来 `export` 的变量。若其环境中没有 `RA2YR_AGENT_ROOT`，应在该 profile 的本地配置中把示例 `cwd` 换成本仓库的实际绝对路径，必要时把 `command` 换成所选 Python 的绝对路径；这些机器值不写回共享示例。也可在之后有意重启 Host 时提供所需环境。

启用配置 HMR 时，profile 补丁可原地加载；HMR 未启用时需要有意重启 Host。不要把“保存成功”或浏览器刷新当作激活证据；必须检查配置项实际激活，并确认模型能看到 `mcp__ra2yr__...` 工具。仅编辑仓库内尚未加载的示例不会生效，也不保证启动时 `--patch` 指向的任意外部文件会被持续监视。

本示例作为 profile 级 MCP 实例加载，会影响其可见作用域内的会话；不是每个会话各有一个独立游戏或 Python 对象池。当前以单 Agent、单局游戏为使用范围。

## 验证

### 离线 stdio 冒烟

从本仓库根目录执行：

```bash
python3 -m unittest discover -s tests -p 'test_ra2yr_observation_smoke.py' -v
```

检查包含真实 Python 子进程的 stdio 握手、工具发现和退出；可在未构建游戏绑定、未运行游戏时执行。它不启动 DSH，不代表已在某个 profile 中完成工具挂载或模型调用验收。

### DSH 内发现与实机读取

连接成功后，工具带有 `mcp__ra2yr__` 前缀，例如 `mcp__ra2yr__query_units`、`mcp__ra2yr__order_units_to_cell`。`ra2yr` 来自配置的 `serverName`，不是远端服务自报名称。工具语义与参数以 [EnginePort 游戏接口](interfaces/engineport.md)和[游戏进程生命周期接口](interfaces/game-process.md)为准；服务源码变更后需重启 MCP 子进程并重新发现工具，已有进程不会自动获得新接口。

在游戏服务就绪后，让模型执行：

> 调用 ra2yr 的游戏信息、己方状态、己方单位和建筑查询，只读取信息。告诉我对局阶段、国家、资金、电力及己方单位和建筑摘要，注明各次观测帧号。

确认实际发生工具调用，返回没有错误，再与游戏画面对照。连续调用可能跨帧；同帧只复用完整转换及对象池更新，仍需读取游戏状态探测帧号。接口字段、未知值和可见性限制以 [EnginePort 说明](interfaces/engineport.md)为准。

## 生命周期与排错

- DSH 管理 stdio 子进程的启动和关闭；不必另外在终端常驻运行同一个 MCP 服务。关闭或重载 MCP 实例不会替你启停游戏。
- 当前 DSH SDK 会进行协议探测，必要时使用 legacy `initialize`；探测可能启动一次临时子进程。因此服务启动本身不能自动操作游戏，本项目在工具调用前不创建游戏连接。
- `!!js` 缺少根目录报错：检查 Host 的环境，而不是只检查当前终端；为现有 Host 使用本地明确路径或安排重启。
- `python3` 或脚本找不到：检查 `command`、`cwd`；解释器路径含空格时仍是一个 YAML 字符串，不要额外拼接 shell 引号。
- 配置项存在但工具不出现：检查插件是否可解析、激活是否失败、命名空间是否重复、当前 Agent 是否有工具可见性限制。初次握手与发现错误看 DSH 的该配置项日志。
- 工具出现但状态读取连接被拒绝：检查 RA2YRCpp 服务和端口；这是游戏连接失败，不是 MCP 工具未注册。
- stdout 必须只包含 MCP JSON-RPC；调试信息使用 stderr。不要在启动命令前后加入会向 stdout 打印提示的 shell 包装。
- DSH 默认可重连失去连接的 MCP 服务。Python 进程重启会重建对象池，之前记录的对象 ID 不可跨进程沿用，应重新查询。

本示例接入 MCP 服务的全部工具，生产、放置、产线控制和三组单位命令会改变当前对局；是否允许模型调用由使用方决定。示例不执行模型提交的 Python Action。

服务端事件由 [dsh-ra2yr-agent](../harness-plugins/dsh/dsh-ra2yr-agent/README.md) 接收：它取代官方 mcp-client 连到同一个服务，把 `notifications/message` 按队列策略投递给游戏会话。安装走 bundle 方式（`dsh plugin add`），配置见该包的 `cordis.patch.yml`。
