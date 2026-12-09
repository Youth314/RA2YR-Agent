# DSH 接入本地 MCP

本项目提供一个 DSH 插件包，用它启动 Python stdio MCP 服务并接收服务端事件，不需要增加 Web 服务或修改 DSH 源码。插件以 bundle 方式装入 profile；MCP 服务本身与接入方式相互独立，其他 MCP 客户端也可直接使用同一服务。

## 前提

首次部署先按[初始化指引](../runtime/setup.md)配置 HOME、加载环境，并使用显式 DSH checkout 构建插件。构建检查与实际 Host 验收是不同层次；当前尚未声明全版本兼容范围，需记录所用宿主 commit 与本机修改。

- DSH 安装中可解析 `@deepseek-ai/dsh-mcp-client`；已能使用其他 MCP 服务的部署通常具备该插件。
- 本仓库可由 Python 3.11 及以上解释器运行；Python 包路径由[启动脚本](../../scripts/run_mcp.py)设置，不要求先安装本项目为包。
- 读取真实游戏数据前，按[游戏侧运行环境](../runtime/README.md)完成构建和准备，使 RA2YRCpp 服务可用。工具发现不要求游戏运行，也不会启动游戏；游戏未就绪时，状态工具会明确报错。

## 配置内容

插件包的 [cordis.patch.yml](../../harness-plugins/dsh/dsh-ra2yr-agent/cordis.patch.yml) 是 Cordis **补丁列表**，`insert` 添加 profile 根 MCP 连接、`ra2yr` 对战预设、`ra2yr-host` 主持预设和本包根行；根行把两个预设的工具与提示词收敛到本服务。`package.json` 的 `dsh.bundle.patch` 指向该文件，安装 bundle 后由 Host 在启动或重载时自动套用。连接只在 profile 根挂一次（`ra2yr-connection`），两个预设各挂一条工具发布行（`ra2yr-tools`）；同一服务只需这一条连接，避免重复连接和重复事件。

| 设置 | 作用 |
| --- | --- |
| `id: ra2yr-connection` | profile 根连接配置标识，整个 profile 只挂一次 |
| `name` | 连接入口 `dsh-ra2yr-agent/connection` |
| `id: ra2yr-tools` | 每个预设的工具发布行，只发布该预设的 `tools` 子集 |
| `serverName: ra2yr` | 模型可见工具的命名空间，区别于配置项 ID |
| `transport: stdio` | Host 管理 Python 子进程，通过 stdin/stdout 交换 MCP 消息 |
| `command` / `args` / `cwd` | 解释器、[启动脚本](../../scripts/run_mcp.py)与工作目录，均为本机绝对路径 |
| `maxPending: 32` | 事件队列上限，达到即立即投递；无目标会话时丢弃最旧并告警 |
| `targetSession` | 事件投递目标；空值投给成功调用 `connect_seat` 的会话 |

补丁按当前 checkout 写死路径；把仓库移到别处或改用虚拟环境解释器时，需要同步修改 profile 中这条配置。`command`、`args` 不是 shell 命令行，不执行 `source`、变量展开或 shell 管道。

游戏连接默认使用 `127.0.0.1:14521`；可在启动 DSH 前设置 `RA2YR_HOST`、`RA2YR_PORT`、`RA2YR_TIMEOUT`，或在配置项的 `env` 中显式指定字符串值。绑定路径等细节见 [EnginePort 运行前提](../engine/README.md#运行前提)。本服务不需要 GitHub token 或模型 API key，配置中不要复制其他 MCP 的凭据。

## 新启动一个 DSH Host

以下步骤用于有意新启动 Host，**不会更新已运行的 GUI**；已有 GUI 的原地接入见下一节。先把插件装进目标 profile：

```bash
dsh plugin add /home/youthz/ra2yr-agent/harness-plugins/dsh/dsh-ra2yr-agent --profile web
```

`dsh plugin` 把参数原样转发给该 profile 目录下的 pnpm，本地目录会以 `link:` 依赖记录；上面的路径按当前 checkout 填写。安装后按平时方式启动该 profile 的 Host。运行前确保不会与另一个 Host 的监听端口冲突；不要为了给现有 GUI 加工具而重复启动 Web 服务。

## 接入已运行的 GUI

先确认该 Host 实际使用的 profile，不能仅凭浏览器 URL 推断。profile 位于 `$DSH_HOME/profiles/<name>/`，其 `package.json` 记录已安装的插件；把插件装进该 profile 后，bundle 补丁会自动插入 MCP 配置，不需要手工合并 `insert` 项。

补丁使用绝对路径，不依赖 Host 进程的环境变量。若解释器或仓库位置与补丁不符，先修改 profile 配置里的 `command`、`cwd`；这些机器值不写回仓库。

启用配置 HMR 时，profile 补丁可原地加载；HMR 未启用时需要有意重启 Host。不要把“保存成功”或浏览器刷新当作激活证据；必须检查配置项实际激活，并确认模型能看到 `mcp__ra2yr__...` 工具。修改插件源码后要重新构建 `lib/` 并在 Host 中重载该配置项，Host 不监视仓库源码。

补丁分层：`dsh-ra2yr-agent/connection` 只在 **profile 根**挂一次；每个预设分别挂本包 `tools` 行，只发布该预设可见的游戏工具。预设 realm 不继承根作用域的工具插件，所以 DSH 默认 `tool-subagent-control` 也分别挂在对战和主持预设中；两个预设仍共享同一 MCP 进程与连接表，而没有挂工具行的会话完全看不到游戏工具。

多个会话可以分别控制同一场对局的不同席位：插件在每次工具调用时把发起会话的标识放进协议侧元数据，服务端据此把调用路由到该会话控制的席位，并在事件上标注目标会话和对局 ID；`connect_seat` 成功后插件清空该会话的旧队列。被接管的会话不会收到广播，下一次工具调用返回 `seat_taken_over`。

## 开一局多人游戏

1. 在「RA2YR 配置」页填好玩家槽位（名字、国家、颜色、出生点）和席位目录池根路径，再点「准备游戏」；准备步骤按 agent 数量并行准备对应目录，其余目录不动，手工写法见[同机多实例](../runtime/build-and-prepare.md#同机多实例)；
2. 主持会话调用 `register_match`，取得 `match_id`、席位信息与 `seat_id`；本工具不返回钥匙；
3. 按需创建或复用玩家会话，并按用户要求分配玩家；`spawn_player` 只是派生新玩家的便利工具，不要求每局新建会话；分配、改配置与起局都以用户要求为准，异常只上报，不自行替用户决定；
4. 主持调用 `get_seat_keys` 读取钥匙表，再把每个席位的有效钥匙交给对应玩家：直接父子会话可用 DSH `send_message`，其他会话需手动中转；玩家调用 `connect_seat` 接管，成功后旧钥匙作废并换发新钥匙（新钥匙不返回给玩家），同时开始接收该席位事件，入局后回执带 `house_id`/`country`；
5. 把开局信息（地图与席位）同步给玩家，等用户确认后调用 `start_match` 启动本局所有实例；起局前会核对各席目录的地图、引擎与共享对局参数；`start_match` 只启动游戏进程，不要求席位已连接，席位可以稍后 `connect_seat`；游戏工具本身仍要求先绑定席位；
6. 自然结束需收到所有席位的 `match_ended` 并确认所有进程已退出；若实例仍运行，调用 `stop_match`。显式停止也只有在所有实例确认停止后才清理席位钥匙和绑定。需要换人时，把该席位当前钥匙交给新会话，由它 `connect_seat` 接管。

`get_seat_keys` 始终返回每个席位当前有效的钥匙，不轮换、不改变持有者；连接成功后会换发新钥匙，旧钥匙立即失效。成功接管后绑定持续有效，普通游戏工具调用无需重复 `connect_seat`；同一会话用新钥匙再次接管自己的席位会再次轮换钥匙，但不会产生接管通知。被其他会话接管的旧持有者在下一次调用时得到 `seat_taken_over`；同一场对局里一个会话只控制一个席位。单席位结束不会清除其他席位的授权；本局所有席位结束且进程全停后才清理整场凭证与绑定。

## 主持预设

「RA2YR 主持」（`id: ra2yr-host`）发布对局生命周期工具（`register_match`、`get_seat_keys`、`list_matches`、`start_match`、`stop_match`），并保留可选的 `spawn_player`，用于派生新玩家（`tool-subagent` 的第二个实例必须使用独立工具名，base bundle 已占用 `subagent`）。

用 `spawn_player` 派生玩家时，子会话默认组合对战预设（`agentPreset: ra2yr`），因此拿到 `connect_seat` 和游戏操作工具，不拿对局生命周期工具；也可复用已有会话并手动交接钥匙。会话间通信由 DSH 默认 `send_message` 提供，与游戏和席位无关；该工具只允许直接父 Agent 与可继续子 Agent 互发消息，兄弟会话需经共同父会话中转。游戏事件仍按当前 holder 的 session 投递；对已结束回合的子 Agent，只有原父 Agent 仍在线且子代理服务可用时才能冷唤醒，否则事件会留在待处理队列并记录告警，待该会话再次运行时处理；收到换席或新局的首条定向事件时会清除旧队列，旧局事件不会带入新局。

对战与主持预设都挂载 DSH 默认 `tool-subagent-control`，提供 `send_message` 和 `interrupt_agent`；RA2YR 掩码显式保留 `send_message`。玩家的对局钥匙不会自动注入，主持需私下手动交接。

MCP 子进程的 stdout 只承载 JSON-RPC：等待服务就绪之类的进度信息一律走 stderr，协议流不会被日志污染。插件把子进程 stderr 的末尾 8 KiB 保留在内存中，供显式 `diagnose()` 读取，不自动转发；传输关闭后下一次明确调用会重新拉起子进程；已经开始的调用发生超时、取消或传输错误时不会自动重放，避免重复副作用。单次工具调用默认超时为 180 秒，足以覆盖多席位冷启动。

主持是预设角色，不是某个会话的独占身份：MCP 不记录“唯一的 host 会话”，任何主持预设会话调用生命周期工具都等效。同时开多个主持会话由使用者自行避免；团队成员（team）工具由团队插件注册在 Agent 自己的作用域里，预设掩码无法隐藏，需要彻底去掉时停用该插件。

## 对战预设

新建会话时选择「RA2YR 对战」（`id: ra2yr`）。该会话保留玩家游戏工具、通信和只读文件／图片／搜索工具；扩展只接纳服务端标记并且部署允许的 Action。主持预设提供生命周期游戏工具与学习仓库维护工具，不因扩展取得玩家操作能力。

根行同时使用 `ctx.tools.restrict()` 收窄继承工具，以及执行期 guard 拒绝不允许的 Agent 自有工具。玩家只保留游戏、通信与只读检索；主持额外保留编辑、命令、skill 与联网，并禁止通过工具审批参数扩大写入范围。两个预设的学习工作目录、底层沙箱和开发链接边界见[学习工作区](../learning/README.md#dsh-工作空间与权限)。

系统提示词由两处决定：预设的 persona 只声明身份，根行的 `keepSections` 决定哪些段落可以进入请求。玩家默认保留 `harness:identity` 与 persona 两段，本仓库的补丁额外保留游戏自己的 `mcp:ra2yr`；主持另外保留 bash、文件与联网工具的说明。CodeGraph、GitHub MCP、MCP resources 与运行时说明都不进入这两类会话。段落按名字精确匹配，因此其他插件新增段落时默认被排除，需要保留就把它加进 `keepSections`。persona 行同时提供 `includeRuntimeContext: false`，通用的可选运行时快照不进入对战请求；角色说明和沙箱策略等 required 上下文仍会提供有效目录与权限边界。

预设的插件列表是声明时的快照：DSH 给内置预设新增子插件时不会自动跟随，升级后需要对照 DSH 的 `standard` 预设复查。

插件包的根入口还提供一张「RA2YR 配置」设置页，用于读写按[应用目录规则](../runtime/storage.md#配置发现与迁移)选择的本机游戏配置：保存带修订号校验，不触发准备；派生文件仍由 [准备步骤](../runtime/build-and-prepare.md)重写，页面上的「准备游戏」按钮以后台任务执行该脚本并轮询结果。页面还核对各目录形态与准备状态（是否存在准备清单、启动器是否存在、生成文件哈希是否相符），用来决定是否跳过准备；输入路径存在性、固定指纹与路径重叠仍由准备步骤负责。

设置页只编辑**目录池**一种形态：顶层写 `instances_root`，席位 `i` 使用 `<root>/inst-<i+1>`，目录数量由 agent 数量决定，不用手填路径，缺失的目录准备时自动创建。

设置页另有「RA2YR 对局」区域（`settings.section`，profile 级，不绑定会话）：显示配置摘要、已注册对局的席位与进程状态、每席明文密钥，并提供注册、启动、停止与强制停止。注册/启动/停止通过 `/api/ra2yr-match/*` 作为后台任务执行，立即返回任务状态；面板轮询 `status`（任务进行中 2 秒，仅对局运行中 15 秒），任务结束后重新读取密钥。MCP 的生命周期调用全局串行，任务进行中的密钥读取会等待任务结束；MCP 子进程不可用时状态仍返回配置摘要与上次对局列表，并标注不可用。

旧配置里的 `target_dir`（单目录）和 `instances`（显式列表）仍然可以被准备脚本和 MCP 读取，但设置页只会显示一条转换提示和一个「转换为目录池」按钮；转换会按当前 `target_dir` 的上级目录猜出根路径，保存前可以修改。

玩家槽位表允许把任意一行设为 Agent（可以多行），agent 行可以填显示名；这些名字会写进各自实例的 `spawn.ini`。准备状态按目录分别显示；池内部分目录已准备、部分缺失时按目录分别处理——已准备的更新、缺失的创建，已存在但没有准备记录的目录会被拒绝接管。

## 验证

### 离线 stdio 冒烟

从本仓库根目录执行：

```bash
python3 -m unittest discover -s tests -p 'test_ra2yr_observation_smoke.py' -v
```

检查包含真实 Python 子进程的 stdio 握手、工具发现和退出；可在未构建游戏绑定、未运行游戏时执行。它不启动 DSH，不代表已在某个 profile 中完成工具挂载或模型调用验收。

### DSH 内发现与实机读取

连接成功后，工具带有 `mcp__ra2yr__` 前缀，例如 `mcp__ra2yr__query_units`、`mcp__ra2yr__order_units_to_cell`。`ra2yr` 来自配置的 `serverName`，不是远端服务自报名称。工具语义与参数以 [EnginePort 游戏接口](../engine/README.md)和[游戏进程生命周期接口](../runtime/game-process.md)为准；服务源码变更后需重启 MCP 子进程并重新发现工具，已有进程不会自动获得新接口。

在游戏服务就绪后，让模型执行：

> 调用 ra2yr 的游戏信息、己方状态、己方单位和建筑查询，只读取信息。告诉我对局阶段、国家、资金、电力及己方单位和建筑摘要，注明各次观测帧号。

确认实际发生工具调用，返回没有错误，再与游戏画面对照。连续调用可能跨帧；同帧只复用完整转换及对象池更新，仍需读取游戏状态探测帧号。接口字段、未知值和可见性限制以 [EnginePort 说明](../engine/README.md)为准。

### 预设边界

重启 Host 后新建两个会话，一个选「RA2YR 对战」，一个保持默认预设，分别核对：

1. 对战会话只包含玩家游戏工具、配置允许的扩展、通信及只读文件工具；默认预设会话不包含游戏工具。
2. 对战会话保留 identity、persona、游戏说明、学习工作区约定和必要权限上下文，不包含 CodeGraph、GitHub MCP 或 MCP resources 段落；默认预设保持原样。
3. 在对战会话开始对话后，会话日志里最新一条 `request/header` 记录的工具集与第 1 条一致；工具可见性以实际请求为准，不以界面上出现的配置为准。

## 生命周期与排错

- DSH 管理 stdio 子进程的启动和关闭；不必另外在终端常驻运行同一个 MCP 服务。关闭或重载 MCP 实例不会替你启停游戏。
- 当前 DSH SDK 会进行协议探测，必要时使用 legacy `initialize`；探测可能启动一次临时子进程。因此服务启动本身不能自动操作游戏，本项目在工具调用前不创建游戏连接。
- `!!js` 表达式由 Host 求值：补丁用环境变量覆盖默认值，缺少变量时退回写死的路径；路径不对会在子进程启动时失败，先核对 profile 中的 `command` 与 `cwd`。
- `python3` 或脚本找不到：检查 `command`、`cwd`；解释器路径含空格时仍是一个 YAML 字符串，不要额外拼接 shell 引号。
- 配置项存在但工具不出现：检查插件是否可解析、激活是否失败、命名空间是否重复、当前 Agent 是否有工具可见性限制。初次握手与发现错误看 DSH 的该配置项日志。
- 工具出现但状态读取连接被拒绝：检查 RA2YRCpp 服务和端口；这是游戏连接失败，不是 MCP 工具未注册。
- stdout 必须只包含 MCP JSON-RPC；调试信息使用 stderr。不要在启动命令前后加入会向 stdout 打印提示的 shell 包装。
- DSH 默认可重连失去连接的 MCP 服务。Python 进程重启会重建对象池，之前记录的对象 ID 不可跨进程沿用，应重新查询。

内置游戏工具仍采用预设显式名单，学习扩展由服务端标记后加入玩家工具集合；可见性配置不能把主持角色变成玩家。生产、放置、产线控制和单位命令会改变当前对局。扩展只加载学习目录中显式登记的受信任 Python 文件，不接受通过工具参数即时提交源码；文件沙箱不隔离 MCP 进程内的扩展执行。

服务端事件由 [dsh-ra2yr-agent](../../harness-plugins/dsh/dsh-ra2yr-agent/README.md) 接收：它取代官方 mcp-client 连到同一个服务，把 `notifications/message` 按队列策略投递给游戏会话。投递策略与配置项见该包的 README 与 `cordis.patch.yml`。
