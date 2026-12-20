# DSH 接入本地 MCP

本项目提供一个 DSH 插件包，用它启动 Python stdio MCP 服务并接收服务端事件，不需要增加 Web 服务或修改 DSH 源码。插件以 bundle 方式装入 profile；MCP 服务本身与接入方式相互独立，其他 MCP 客户端也可直接使用同一服务。

## 前提

首次部署先按[初始化指引](../runtime/setup.md)配置 HOME、加载环境，并使用显式 DSH checkout 构建插件。插件 `package.json` 的 `engines.dsh` 声明 `>=0.3.0-rc.4 <0.3.0-rc.5`，只放行本次验收的 `0.3.0-rc.4`；该范围不代表其他版本兼容，实际验证 commit、Node/pnpm 与未验证范围见[兼容性矩阵](../compatibility.md)。构建检查与实际 Host 验收是不同层次，部署时仍应记录所用宿主 commit 与本机修改。

- DSH 安装中可解析 `@deepseek-ai/dsh-mcp-client`；已能使用其他 MCP 服务的部署通常具备该插件。
- 本仓库可由 Python 3.11 及以上解释器运行；Python 包路径由[启动脚本](../../scripts/run_mcp.py)设置，不要求先安装本项目为包。
- 读取真实游戏数据前，按[游戏侧运行环境](../runtime/README.md)完成构建和准备，使 RA2YRCpp 服务可用。工具发现不要求游戏运行，也不会启动游戏；游戏未就绪时，状态工具会明确报错。

## 配置内容

插件包的 [cordis.patch.yml](../../harness-plugins/dsh/dsh-ra2yr-agent/cordis.patch.yml) 是 Cordis **补丁列表**，`insert` 添加 profile 根 MCP 连接、单个 `ra2yr` 对战预设和本包根行；根行负责该预设的提示词段落过滤与设置页 RPC 路由。`package.json` 的 `dsh.bundle.patch` 指向该文件，安装 bundle 后由 Host 在启动或重载时自动套用。连接只在 profile 根挂一次（`ra2yr-connection`），预设挂一条工具发布行（`ra2yr-tools`）、一条 `game_python` 适配器行（`ra2yr-game-python`）和一条 `@deepseek-ai/dsh-tool-registry-native` 行；同一服务只需这一条连接，避免重复连接和重复事件。

| 设置 | 作用 |
| --- | --- |
| `id: ra2yr-connection` | profile 根连接配置标识，整个 profile 只挂一次 |
| `name` | 连接入口 `dsh-ra2yr-agent/connection` |
| `id: ra2yr-tools` | 预设在根连接上发布的工具子集 |
| `id: ra2yr-game-python` | 预设的 `game_python` 适配器，依赖 `tool-jobs` 的 `ctx.jobs` |
| `id: tool-registry-native` | 预设内的 native 工具根，`config.allow` 精确限定模型工具面 |
| `serverName: ra2yr` | 模型可见工具的命名空间，区别于配置项 ID |
| `transport: stdio` | Host 管理 Python 子进程，通过 stdin/stdout 交换 MCP 消息 |
| `command` / `args` | 解释器与[启动脚本](../../scripts/run_mcp.py)；`cwd` 自动解析到链接包所在仓库，可用 `RA2YR_AGENT_ROOT` 覆盖 |
| `maxPending: 32` | 事件队列上限，达到即立即投递；无目标会话时丢弃最旧并告警 |
| `targetSession` | 事件投递目标；空值投给成功调用 `connect_seat` 的会话 |

连接的 `cwd` 优先使用显式配置，其次 `RA2YR_AGENT_ROOT`，最后是链接包所在仓库；不再依赖 Host 的当前工作目录。找不到 `scripts/run_mcp.py` 时启动会明确失败，初次握手默认 15 秒超时。`command`、`args` 不是 shell 命令行，不执行 `source`、变量展开或 shell 管道。

游戏连接默认使用 `127.0.0.1:14521`；可在启动 DSH 前设置 `RA2YR_HOST`、`RA2YR_PORT`、`RA2YR_TIMEOUT`，或在配置项的 `env` 中显式指定字符串值。绑定路径等细节见 [EnginePort 运行前提](../engine/README.md#运行前提)。本服务不需要 GitHub token 或模型 API key，配置中不要复制其他 MCP 的凭据。预设内的 `web_search`/`web_fetch` 使用 profile 已有的 Web 搜索 provider 与凭据，不经过本 MCP。

## 新启动一个 DSH Host

以下步骤用于有意新启动 Host，**不会更新已运行的 GUI**；已有 GUI 的原地接入见下一节。先把插件装进目标 profile：

```bash
dsh plugin --profile web add "$PWD/harness-plugins/dsh/dsh-ra2yr-agent"
```

`dsh plugin` 把参数原样转发给该 profile 目录下的 pnpm，本地目录会以 `link:` 依赖记录；上面的路径按当前 checkout 填写。安装后按平时方式启动该 profile 的 Host。运行前确保不会与另一个 Host 的监听端口冲突；不要为了给现有 GUI 加工具而重复启动 Web 服务。

## 接入已运行的 GUI

先确认该 Host 实际使用的 profile，不能仅凭浏览器 URL 推断。profile 位于 `$DSH_HOME/profiles/<name>/`，其 `package.json` 记录已安装的插件；把插件装进该 profile 后，bundle 补丁会自动插入 MCP 配置，不需要手工合并 `insert` 项。

补丁使用绝对路径，不依赖 Host 进程的环境变量。若解释器或仓库位置与补丁不符，先修改 profile 配置里的 `command`、`cwd`；这些机器值不写回仓库。

启用配置 HMR 时，profile 补丁可原地加载；HMR 未启用时需要有意重启 Host。不要把“保存成功”或浏览器刷新当作激活证据；必须检查配置项实际激活，并确认模型能看到 `mcp__ra2yr__...` 工具。修改插件源码后要重新构建 `lib/` 并在 Host 中重载该配置项，Host 不监视仓库源码。

补丁分层：`dsh-ra2yr-agent/connection` 只在 **profile 根**挂一次；预设挂本包 `tools` 行，只发布它名单里的游戏工具。预设不继承根作用域的插件行，所以 `agent-instructions`、文件、文件检索、bash、后台作业、联网检索工具、`tool-registry-native`、`ra2yr-tools` 与 `game_python` 适配器都挂在预设自己的组合里。预设固定使用自己的 native 工具根，不支持 PTC 编程模式；Agent 从根作用域继承的工具由该 root 按 `config.allow` 精确名单过滤，不再需要根行遮罩。`allow` 是静态精确名单，不支持前缀或通配；新增模型或 MCP 工具须同步 `cordis.patch.yml` 的 `allow`、提示词工具段名单与测试。没有挂工具行的会话完全看不到游戏工具。

多个会话可以分别控制同一场对局的不同席位：插件在每次工具调用时把发起会话的标识放进协议侧元数据，服务端据此把调用路由到该会话控制的席位，并在事件上标注目标会话和对局 ID；`connect_seat` 成功后插件清空该会话的旧队列。被接管的会话不会收到广播，下一次工具调用返回 `seat_taken_over`。

## 开一局多人游戏

1. 在「RA2YR 配置」页填好玩家槽位（名字、国家、颜色、出生点）和席位目录池根路径，再点「准备游戏」；准备步骤按 agent 数量并行准备对应目录，其余目录不动，手工写法见[同机多实例](../runtime/build-and-prepare.md#同机多实例)；
2. 打开「RA2YR 对局」设置区，点「注册对局」取得席位信息；本步骤不返回钥匙；
3. 按需创建或复用玩家会话；玩家会话选「RA2YR 对战」预设，工作目录选该玩家自己的工作区，例如 `D:\RA2YR\agents\player-a`；
4. 在席位面板读取每席明文钥匙，手动交给对应玩家会话；玩家调用 `connect_seat` 接管，成功后旧钥匙作废并换发新钥匙（新钥匙不返回给玩家），同时开始接收该席位事件，入局后回执带 `house_id`/`country`；
5. 点「启动对局」启动本局所有实例；起局只启动游戏进程，不要求席位已连接，席位可以稍后 `connect_seat`；游戏工具本身仍要求先绑定席位；
6. 自然结束需收到所有席位的 `match_ended` 并确认所有进程已退出；若实例仍运行，在面板点「停止对局」或「强制停止」。显式停止也只有在所有实例确认停止后才清理席位钥匙和绑定。重新准备过目录或注册状态异常时，点「重置注册」：面板会结束所有已注册对局、作废旧密钥，并按当前配置重新注册。需要换人时，把该席位当前钥匙交给新会话，由它 `connect_seat` 接管。

对局生命周期由「RA2YR 对局」设置区在 profile 根连接上通过 MCP 调用，不经过 agent 工具；因此玩家会话看不到也不需要 `register_match`、`start_match`、`stop_match`、`get_seat_keys` 或 `list_matches`。

`get_seat_keys` 始终返回每个席位当前有效的钥匙，不轮换、不改变持有者；连接成功后会换发新钥匙，旧钥匙立即失效。成功接管后绑定持续有效，普通游戏工具调用无需重复 `connect_seat`；同一会话用新钥匙再次接管自己的席位会再次轮换钥匙，但不会产生接管通知。被其他会话接管的旧持有者在下一次调用时得到 `seat_taken_over`；同一场对局里一个会话只控制一个席位。单席位结束不会清除其他席位的授权；本局所有席位结束且进程全停后才清理整场凭证与绑定。

## 单预设

「RA2YR 对战」（`id: ra2yr`）是唯一的游戏预设。它挂载 persona、compaction、`agent-instructions`、`tool-fs`、`tool-fs-search`、`tool-bash`、`tool-jobs`、`tool-web`、`tool-registry-native`、本包 `tools` 行和 `game_python` 适配器行：

- `tools` 只发布 `connect_seat`；注册、启动、停止、列对局与读钥匙这 5 个对局管理工具仍定义在 MCP 服务中，但只由「RA2YR 对局」设置区通过 profile 根连接调用，不发布给玩家会话。
- `tool-registry-native` 的 `config.allow` 精确列出 14 个模型工具：工作区文件与检索、bash、后台作业、联网检索工具，以及 `mcp__ra2yr__connect_seat` 与 `mcp__ra2yr__game_python`；`read_image` 需要 `attachments` 服务才注册。`tool-fs` 的 `applyPatch` 保持 `false`，文件编辑面只有 `write` 与 `edit`。新增模型或 MCP 工具须同步 `allow`、提示词工具段名单与测试；由 `ra2yr-tools` 发布的 MCP 工具还须同步 `cordis.patch.yml` 的 `ra2yr-tools.config.tools` 名单。
- `game_python` 由 `ra2yr-game-python` 适配器以 `mcp__ra2yr__game_python` 发布；适配器把 MCP 的 `game_python_start` / `game_python_read` / `game_python_cancel` / `game_python_current` 控制工具包装成 DSH 作业（`kind: game_python`）。前台调用等待 `timeout_s`，超时转后台并保留作业；后台用 `job_output` / `job_kill` / `job_list` 收尾。参数、作业语义和依赖见 [插件包 README](../../harness-plugins/dsh/dsh-ra2yr-agent/README.md#game_python-适配器)。
- 联网检索由预设自己挂载的 `tool-web` 提供，发布 `web_search` 与 `web_fetch`；它们复用 profile 的 `web` 服务与搜索 provider，不经过本 MCP。
- 会话拥有自己的长期工作区（DSH 会话工作目录）。工作区里的 `AGENTS.md` 作为基线上下文进入请求，`notes/` 与 `helpers/` 分别保存长期经验和可复用 Python。
- 文件沙箱保持启用：`sandbox-policy` 按会话 cwd 解析 `workspace-write` 根，bash 与文件工具被限制在该工作区内；需要超出工作区的写操作由 DSH 审批策略处理。
- 不再有主持预设、`spawn_player`、`send_message`/子代理控制工具，也不再有共享学习仓库；学习与维护由人在 DSH 里完成。

系统提示词由预设的 persona、本服务 `mcp:ra2yr` instructions 和各工具自己的段落组成，根行的 `keepSections` 精确决定哪些段落可以进入请求。默认保留 `harness:identity`、persona 两段、`mcp:ra2yr`，以及 `tool:read`、`tool:write`、`tool:edit`、`tool:glob`、`tool:grep`、`tool:bash`、`tool:jobs`、`tool:web_search`、`tool:web_fetch`。被排除的活跃段落以空文本返回，撤回该会话已提交的旧指令；退役通知段原样保留；`complete` 段无法由该过滤器移除，遇到时告警并原样保留，属于已知边界（预设自身不启用 `persona.complete`）。CodeGraph、GitHub MCP、MCP resources、deliverable 与运行时说明都不进入该会话；段落按名字精确匹配，工具段维护在 [sections.ts](../../harness-plugins/dsh/dsh-ra2yr-agent/src/sections.ts) 的静态名单中，新增工具时要同步 `keepSections`、该名单与测试。

persona 行不再关闭运行时上下文：agent 需要看到自己的工作目录、文件策略和审批策略。预设的插件列表是声明时的快照，DSH 给内置预设新增子插件时不会自动跟随。

插件包的根入口提供「RA2YR 配置」设置区（`settings.section`），用于读写按[应用目录规则](../runtime/storage.md#配置发现与迁移)选择的本机游戏配置：保存带修订号校验，不触发准备；派生文件仍由 [准备步骤](../runtime/build-and-prepare.md)重写，页面上的「准备游戏」按钮以后台任务执行该脚本并轮询结果。页面还核对各目录形态与准备状态（是否存在准备清单、启动器是否存在、生成文件哈希是否相符），用来决定是否跳过准备；输入路径存在性、固定指纹与路径重叠仍由准备步骤负责。

「RA2YR 配置」设置区只编辑**目录池**一种形态：顶层写 `instances_root`，席位 `i` 使用 `<root>/inst-<i+1>`，目录数量由 agent 数量决定，不用手填路径，缺失的目录准备时自动创建。

另一个「RA2YR 对局」设置区（`settings.section`，profile 级，不绑定会话）：显示配置摘要、已注册对局的席位与进程状态、每席明文密钥，并提供注册、启动、停止、强制停止与重置注册。注册/启动/停止/重置通过 `/api/ra2yr-match/*` 作为后台任务执行，立即返回任务状态；重置会先结束现有对局，再按当前配置重新注册。面板轮询 `status`（任务进行中 2 秒，仅对局运行中 15 秒），任务结束后重新读取状态和密钥。MCP 的生命周期调用全局串行，任务进行中的密钥读取会等待任务结束；MCP 子进程不可用时状态仍返回配置摘要与上次对局列表，并标注不可用。

旧配置里的 `target_dir`（单目录）和 `instances`（显式列表）仍然可以被准备脚本和 MCP 读取，但「RA2YR 配置」设置区只会显示一条转换提示和一个「转换为目录池」按钮；转换会按当前 `target_dir` 的上级目录猜出根路径，保存前可以修改。

玩家槽位表允许把任意一行设为 Agent（可以多行），agent 行可以填显示名；这些名字会写进各自实例的 `spawn.ini`。准备状态按目录分别显示；池内部分目录已准备、部分缺失时按目录分别处理——已准备的更新、缺失的创建，已存在但没有准备记录的目录会被拒绝接管。

## 验证

### 离线 stdio 冒烟

从本仓库根目录执行：

```bash
python3 -m unittest discover -s tests -p 'test_ra2yr_observation_smoke.py' -v
```

检查包含真实 Python 子进程的 stdio 握手、工具发现和退出；可在未构建游戏绑定、未运行游戏时执行。它不启动 DSH，不代表已在某个 profile 中完成工具挂载或模型调用验收。

### DSH 内发现与实机读取

连接成功后，工具带有 `mcp__ra2yr__` 前缀，例如 `mcp__ra2yr__connect_seat`、`mcp__ra2yr__game_python`。`ra2yr` 来自配置的 `serverName`，不是远端服务自报名称。工具语义与参数以 [game_python API](../engine/ui/game-python-api.md)和[游戏进程生命周期接口](../runtime/game-process.md)为准；服务源码变更后需重启 MCP 子进程并重新发现工具，已有进程不会自动获得新接口。

在游戏服务就绪后，让模型执行：

> 用 `game_python` 调用 `game.observe.game_info()`、`game.observe.player_state()`、`game.observe.units()` 和 `game.observe.buildings()`，只读取信息。告诉我对局阶段、国家、资金、电力及己方单位和建筑摘要，注明各次观测帧号。

确认实际发生工具调用，返回没有错误，再与游戏画面对照。连续调用可能跨帧；同帧只复用完整转换及对象池更新，仍需读取游戏状态探测帧号。接口字段、未知值和可见性限制以 [EnginePort 说明](../engine/README.md)为准。

### 预设边界

重启 Host 后新建两个会话，一个选「RA2YR 对战」，一个保持默认预设，分别核对：

1. 对战会话的工具集只包含 `config.allow` 精确列出的 14 个模型工具：`mcp__ra2yr__connect_seat`、`mcp__ra2yr__game_python`、工作区文件与检索、bash、后台作业与联网检索工具；不含 CodeGraph、skill、子代理控制或其他 MCP 工具。游戏预设固定使用自己的 native 工具根，不随 profile 根切换到 PTC；默认预设会话保持原有工具且不包含游戏工具。
2. 对战会话保留 identity、persona、游戏说明、工作区的 `AGENTS.md` 与 web 工具说明，不包含 CodeGraph、GitHub MCP 或 MCP resources 段落；默认预设保持原样。
3. 在对战会话开始对话后，会话日志里最新一条 `request/header` 记录的工具集与第 1 条一致；工具可见性以实际请求为准，不以界面上出现的配置为准。

## 生命周期与排错

- DSH 管理 stdio 子进程的启动和关闭；不必另外在终端常驻运行同一个 MCP 服务。关闭或重载 MCP 实例不会替你启停游戏。
- 当前 DSH SDK 会进行协议探测，必要时使用 legacy `initialize`；探测可能启动一次临时子进程。因此服务启动本身不能自动操作游戏，本项目在工具调用前不创建游戏连接。
- `!!js` 表达式由 Host 求值：补丁用环境变量覆盖默认值，缺少变量时退回写死的路径；路径不对会在子进程启动时失败，先核对 profile 中的 `command` 与 `cwd`。
- `python3` 或脚本找不到：检查 `command`、`cwd`；解释器路径含空格时仍是一个 YAML 字符串，不要额外拼接 shell 引号。
- 配置项存在但工具不出现：检查插件是否可解析、激活是否失败、命名空间是否重复、当前 Agent 是否有工具可见性限制，以及预设 `tool-registry-native` 的 `allow` 是否列出该工具名（精确匹配，无前缀或通配）。初次握手与发现错误看 DSH 的该配置项日志。
- 工具出现但状态读取连接被拒绝：检查 RA2YRCpp 服务和端口；这是游戏连接失败，不是 MCP 工具未注册。
- stdout 必须只包含 MCP JSON-RPC；调试信息使用 stderr。不要在启动命令前后加入会向 stdout 打印提示的 shell 包装。
- DSH 默认可重连失去连接的 MCP 服务。Python 进程重启会重建对象池，之前记录的对象 ID 不可跨进程沿用，应重新查询。

游戏工具面由预设 `tool-registry-native` 的 `allow` 与 `ra2yr-tools` 的 `tools` 名单共同限定，`apply_patch` 保持关闭；`game_python` 是脚本入口，由 DSH 适配器发布，`code`/`file` 由受控 worker 执行，不接受绕过工作区的路径。生产、放置、产线控制和单位命令会改变当前对局。

服务端事件由 [dsh-ra2yr-agent](../../harness-plugins/dsh/dsh-ra2yr-agent/README.md) 接收：官方 mcp-client 没有公开的 `notifications/message` 消费入口，本包自持连接连到同一个服务，把 `notifications/message` 按队列策略投递给游戏会话。投递策略与配置项见该包的 README 与 `cordis.patch.yml`。
