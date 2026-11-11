# dsh-ra2yr-agent

DSH bundle that connects the RA2YR MCP server and delivers its events to the game agent.

## 为什么需要它

原版 `@deepseek-ai/dsh-mcp-client` 把 SDK 的 `Client` 藏在内部，只暴露 `resources` 与 `instructions()`，因此插件拿不到 `notifications/message`。本包自己持有一条连接，工具注册仍复用公开的 `createMcpToolDefinition`，模型看到的工具名与 schema 不变。

## 配置

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `serverName` | 必填 | 工具命名空间，也是事件过滤依据 |
| `transport` | `stdio` | `stdio` 或 `streamable-http` |
| `command` / `args` / `env` / `cwd` | — | stdio 传输的子进程参数 |
| `url` / `headers` | — | Streamable HTTP 传输 |
| `toolCallTimeoutMs` | 180000 | 单次工具调用超时 |
| `maxPending` | 32 | 队列上限，达到即立即投递 |
| `targetSession` | `''` | 投递目标；空则回退到成功调用 `connect_seat` 的会话，多会话时建议显式指定 |

## 对战预设与工具收敛

bundle 补丁同时声明 `ra2yr` 对战预设：MCP 连接在 profile 根挂一次，两个预设各挂一条 `ra2yr-tools` 行，只发布该预设可见的工具；没有挂工具行的会话看不到游戏工具。同包的根入口 `dsh-ra2yr-agent`（`lib/index.js`）负责把该预设的 Agent 收敛到本服务的工具与提示词段落；`dsh-ra2yr-agent/mcp`（`lib/mcp.js`）仍作为兼容入口导出，当前补丁不挂它。

| 键 | 默认 | 说明 |
| --- | --- | --- |
| `presetId` | `ra2yr` | 受约束的预设标识 |
| `toolPrefix` | `mcp__ra2yr__` | 游戏工具名前缀，文件与通信工具另按角色名单开放 |
| `keepSections` | harness identity 与 persona 两段 | 玩家请求允许保留的系统提示词段落名 |
| `hostKeepSections` | 上述两段、`mcp:ra2yr` 与维护工具说明 | 主持请求允许保留的段落名 |

根入口在 `agent/created`、`agent-preset/selected` 和 `tools/change` 时更新工具 allow 名单：玩家保留游戏工具、通信与只读文件／图片／搜索；主持在此之上保留编辑、命令、skill 与联网。继承工具通过 `ctx.tools.restrict({allow})` 收窄，执行期 guard 同时覆盖 Agent 自有注册工具，拒绝未允许工具和权限升级参数。玩家工具行的 `includeExtensions:true` 将服务端严格标记 `_meta.ra2yr_extension:true` 的工具加入静态名单；主持保持原名单且不接纳扩展。

工具收敛不涉及系统提示词：CodeGraph、GitHub MCP、MCP resources、交付与运行时说明都由各自的插件注册成段落。根入口因此在 `system-prompt/assemble` 里分别按 `keepSections` 与 `hostKeepSections` 过滤两个角色的段落：主持保留 bash、文件与联网工具的说明，但 CodeGraph、GitHub MCP 等无关段落仍然排除；其他预设原样返回。默认保留 `harness:identity` 与 persona 的两段；本仓库的补丁额外保留 `mcp:ra2yr`，让游戏自己的工具说明随服务端更新。

表单分成「对局」「地图」「显示」三个页签，切换页签不丢失未保存的草稿。「对局」页只有玩家槽位与对局两张卡片，槽位在上；科技等级与随机种子在展开「高级配置」后并入对局卡片。「地图」页只放地图选择；「显示」页放显示设置，展开高级配置后追加后端、归档路径与准备路径。JSON 视图不分区，仍编辑整份文档。未填写的字段以占位符显示准备脚本的默认值，开关显示生效状态，只有改动过的字段才会写入文件。

预设的 persona 只声明身份；工具能力与结果语义属于服务端下发的 `mcp:ra2yr`，怎么打属于 Agent 自己，两者都不在 persona 里重复。persona 行还负责 `includeRuntimeContext: false`，抑制可选通用快照；角色说明、工作目录与权限等 required 上下文仍由相应服务提供。

## 角色权限

工具面由预设决定，没有运行时模式切换：玩家只执行对局并只读检索学习资料，主持在管理对局之外常驻维护学习仓库。

- 玩家：游戏工具、`send_message`、`read`／`read_image`／`glob`／`grep`；写入、命令、skill 与联网都不可用。
- 主持：生命周期与 `spawn_player`，以及编辑、命令、skill、`web_search`／`web_fetch`；写入限于 learning，已有 read-only 策略不会自动提升。

维护插件只挂在主持预设：玩家组合不挂 bash、skill 与 web，因此即使掩码出错也没有可越界的工具。赛后由玩家通过 `send_message` 把结论交给主持统一写入。persona 行的 `includeRuntimeContext: false` 让请求缺少可选目录快照，所以角色上下文自己声明工作目录。

两个预设在首轮步骤前把有效 cwd 设为已初始化的学习目录，同时本包根沙箱策略将对应预设的写入根限制到该目录；主仓链接只读、部署配置不可写。原始 session header 保持不变。工作空间初始化、策略替换与升级注意事项统一见[学习工作区](../../../docs/learning/README.md#dsh-工作空间与权限)。

调用已经开始后遇到超时、取消或异常，不自动重放或主动 dispose 共享连接；只有传输实际关闭后，下一次明确调用才重新连接。命令结果未知时应查询对账，不盲目重试。

## 设置页

表单里的对局字段与槽位词汇来自 `src/spawn-fields.generated.ts`，它由 `scripts/gen_spawn_fields.py` 从 `src/ra2yr_agent/spawn_schema.py` 生成；不要手改生成文件。

bundle 的根入口同时提供一张设置页（`settings.section`，标题「RA2YR 配置」），编辑本机运行配置；派生文件不在页面上编辑。

浏览器半边通过 DSH 已鉴权的 `/api` 桥调用配置端点：`ra2yr-config/status` 返回配置文件路径、来源、内容哈希修订号、解析结果与准备记录摘要（含各目录记录的准备状态与生成文件校验结果）；`ra2yr-config/save` 接收草稿与它基于的修订号，重读文件后比对，不一致就以 `game-runtime/conflict` 拒绝，一致才用临时文件加重命名替换。

保存只落盘，不触发准备：准备会重写数 GiB 的目录、要求游戏已关闭且失败无回滚，因此页面上的「准备游戏」是独立动作，需要先确认。

玩家槽位表的位置、颜色、国家可以临时设为「空」，用每列表头的「随机」只填补该列为空的行（国家不查重）；保存前这些字段必须补全，空值会先被页面拒绝，再由宿主校验兜底。

准备以后台任务运行，页面每 0.5 秒轮询一次状态（不重叠请求），而不是让一个请求挂几分钟：目标目录不存在时执行新建（不带 `--update`），已存在准备记录时执行 `--update`，二者都不成立时拒绝并说明原因。命令固定为 `<python> scripts/prepare_game.py --config <绝对路径> [--update] --prepare-state <JSON>`，工作目录是仓库根，不经 shell；单次最多 600 秒，超时终止并保留状态；stdout 与 stderr 各保留末尾 8 KiB 供页面显示。同一时刻只允许一个准备任务。准备状态写进各目录清单：只有每个已准备目录记录的输入指纹与当前配置一致、且 `spawn.ini`、`spawnmap.ini`、`instance.json`、`ra2yrcpp.json` 仍与清单哈希相符时才跳过；任一目录由别的配置准备过或生成文件被改过都会重新准备。页面上的配置校验只覆盖结构（类型、枚举、范围、未知键）；输入路径存在性、固定指纹与路径重叠由 `prepare_game.py` 负责。TS 侧还会检查目标目录形态、清单可读性、启动器与四个生成文件哈希，用来决定能否跳过准备。

准备任务面板按实际执行顺序展示步骤、说明和已完成步骤数，执行中有旋转与呼吸提示，完成后显示阶段耗时，失败或超时停止动效并保留失败位置及日志。阶段由脚本的[进度与计时输出](../../../docs/runtime/build-and-prepare.md#耗时输出与摘要复用)驱动，不按时间推算百分比或剩余时间；完整目录校验不会出现在仅更新对局设置的步骤中。输入校验可展示源码核验、资源发现等子步骤。未报告的步骤不标成完成，旧脚本仍可使用任务状态和日志；系统启用“减少动态效果”时关闭动画。

`RA2YR_AGENT_HOME` 是显式配置的宿主原生绝对路径（WSL 下为 Linux 路径），不得含 `..` 或符号链接组件；不会从系统 `$HOME`、用户目录或当前目录推导它。配置默认位于 `$RA2YR_AGENT_HOME/config/game-runtime.local.json`；显式 `RA2YR_GAME_CONFIG` 优先，仍兼容读取旧配置。未设置 `RA2YR_AGENT_HOME` 时仅兼容仓库内的 `config/game-runtime.local.json`，不创建用户目录；无效 HOME 在请求配置时返回 `game-runtime/config-location` 错误，不阻止插件加载。页面显示的「来源」一行区分显式路径和默认路径。

保存允许仓库内路径；仓库外路径必须位于 `$RA2YR_AGENT_HOME/config/`，旧的外部 `RA2YR_GAME_CONFIG` 不能绕过此边界。同时检查真实祖先路径，拒绝符号链接父目录或配置文件逃出允许目录；读取不会创建目录，成功保存时才按需创建父目录，并保留修订号冲突检查。临时文件独占创建后重命名替换；这不是针对其他进程恶意并发替换父目录的文件系统沙箱。MCP 子进程在原有环境清理基础上显式继承 `RA2YR_AGENT_HOME` 与 `RA2YR_GAME_CONFIG`，插件 `env` 仍可显式覆盖；准备子进程继承宿主环境。

### 地图选择

在「地图」面板填写 `maps_dir` 的绝对 WSL 路径，列表自动扫描，也可点「刷新列表」重扫；只列出该目录当前层的普通 `.map` 文件，扩展名不区分大小写，不递归扫描。`maps_dir` 可省略或留空，且不要求目录存在才能保存配置；无法扫描时单独显示错误，其他配置仍可编辑。

列表显示 `[Basic] Name`（缺失时使用文件名）与地图实际定义的玩家出生点数，支持按名称或文件名搜索。名称尝试 UTF-8、GB18030/GBK、Windows-1252 解码；旧编码无法可靠自动判定，可能出现乱码。选择后只更新草稿中的 `map_file`，槽位限制随草稿刷新，不修改已有玩家配置；换小地图后若已有玩家超额或出生点无效，页面会提示并禁用准备，准备脚本也会拒绝同一状态；可点「清空超额槽位并重排出生点」明确调整草稿，再保存并准备。手工填写纯 INI 地图路径仍可用。

选中列表地图时按需读取同目录、同名主干的 PNG 文件（`.png` 扩展名不区分大小写），没有则显示占位，损坏图片或读取失败会单独提示；不解码 `[PreviewPack]`，不支持 `.mmx/.yro` 容器。预览检查 PNG 签名、IHDR 与尺寸，不保证完整图片可解码。

扫描每次最多检查 4096 个目录项、256 张地图、64 MiB 地图内容，每张地图不超过 4 MiB；PNG 不超过 8 MiB、每边 8192 像素、总计 16777216 像素。限制触发会报错或给出截断提示，坏地图逐项提示，不自动修改或删除文件。不接受符号链接地图或预览，预览路径只能指向目录内直接包含的地图。

地图读取端点为 `ra2yr-config/maps`（目录列表）、`ra2yr-config/map`（草稿地图槽位）、`ra2yr-config/map-preview`（选中地图的 PNG data URL）；请求可带草稿 `directory` / `path`，不必先保存。配置保存与准备仍是独立动作：仅改 `maps_dir` 不需要重建游戏文件，修改 `map_file` 则要求完整更新。

## 宿主生命周期日志

只有显式配置 `RA2YR_AGENT_HOME` 时才启用宿主 JSONL；无 HOME 不创建日志或用户目录。日志位于 `$RA2YR_AGENT_HOME/logs/<run>/<seat>/<instance>/host.jsonl`，宿主 instance 为进程级唯一标识；`RA2YR_RUN_ID`、`RA2YR_SEAT` 使用安全单段标识，未提供时分别生成运行 UUID、使用 `host`；可选 `RA2YR_BUILD_ID` 只接受相同格式。MCP 与准备子进程继承运行、席位、独立子进程 instance 和进程上下文 trace。每次 MCP 调用在 `_meta.ra2yr_trace_id` 中携带新 trace，不改变模型参数。

默认记录每次工具调用的生命周期（含 `get_`、`list_`、`query_`、`read_`、`inspect_`、`describe_` 开头的只读调用）、连接异常与进程退出；设置 `RA2YR_HOST_LOG_QUERIES=errors` 后只记录失败的只读调用。内部 `HostLogOptions.diagnostics` 开启后追加只读调用的内容项数摘要；`HostLogOptions.quietQueries` 可覆盖环境变量的行为。记录采用 `schema_version=1`、UTC `wall_time`、字符串纳秒 `mono_ns`，关联 run/seat/process/instance/build/trace，命令名、组件、阶段、结果及错误分类均按白名单输出。绝不自动保存完整参数、结果、密钥、任意异常正文或 stdout/stderr。MCP stderr 只保留内存末尾，显式 `diagnose()` 才返回；准备输出仍由原有内存快照展示。

每流单文件最多 8 MiB，最多保留当前文件及 `.1`、`.2`、`.3`；仅轮转当前宿主流，不清理历史运行或 `diagnostics`。单条最多 4 KiB，队列与在途批次合计最多 1024 条；满时丢弃新事件。写入、统计与轮转全部异步，跨 Python/TS 使用 `logs/.quota-lock` 目录互斥；锁已存在就丢当前批次并计数，不等待或清理别人的锁。锁内扫描不跟随符号链接，`logs` 总量达到 512 MiB 时停止新增文件及追加并固定告警；只能手工处理历史或遗留锁，不会自动清理。

日志故障与命令执行隔离，不改变结果、不重试命令；丢弃或故障只产生有界固定 stderr 提示及计数。内部 `HostLogger.stats()`、`flush()` 提供状态和尽力刷出，显式 `export()` 在未启用或日志写入/读取失败时明确报错；不会自动生成诊断归档。准备子进程记录实际退出码与 signal；MCP SDK 不公开它们，记录 `null` 与 `reason: unavailable`，不读取 SDK 私有进程字段。阈值可通过内部构造选项调整以便测试，尚无新增设置页。

## 投递策略

信封来自服务端通知的 `params.data`：`{notice, frame, data, urgent}`。

| 条件 | 动作 |
| --- | --- |
| 目标 Agent 空闲 | `followup`，开新轮次 |
| `urgent: true` | `cancel({kind:'user'}, {keepInbox:true})` → `followup`，积压一并打包 |
| 运行中且非紧急 | 入队；在下一个 `agent/pre-step` 一次性注入并清空 |
| 运行中队列达到 `maxPending` | 立即投递，不丢事件 |
| 运行中转空闲（队列非空） | `followup` 送出积压 |
| 无目标会话且队列满 | 丢弃最旧并告警，不静默丢失 |

同名事件合并为一条，计数累加，最多保留 8 个样本 payload。一轮的最后一步之后到达的事件靠“转空闲”那次投递送出，不需要等下一次用户输入。

## 目标会话

`targetSession` 为空时，投递目标是**成功调用 `connect_seat` 的那个会话**；子 agent 调用会把归属带过去。没有归属时事件留在队列里，连 `urgent` 也只入队，绑定归属时整队丢弃并记日志，因为连接之前的事实已经过期。

配置了 `targetSession` 时它优先于归属，用于固定到指定会话。

## 限制

- 不实现后台自动重连：连接断开后，下一次工具调用会按需重新拉起一次；仍失败时需重载插件。
- 不代理 MCP resources：本服务当前不提供资源。
- 事件不持久化：插件未加载时发出的通知会丢失。
- 颜色只有名称没有色块：实际 RGB 定义在游戏的 `rulesmd.ini` 里，尚未测绘。
- 「准备游戏」只执行新建或 `--update`；被手工改过的生成文件会先被哈希校验发现并阻止准备，需要 `--repair-generated` 时仍要手工运行脚本。
- 设置页只支持单机「一个 Agent + 若干电脑」；槽位配置见[玩家槽位](../../../docs/runtime/build-and-prepare.md#玩家槽位)。

## 开发

先按所选 DSH checkout 自身的说明安装依赖并构建其类型声明，再显式指定该目录；请将 `DSH_ROOT` 设置为该 checkout 的绝对路径。入口不会自动安装依赖、修改 DSH 或创建 node_modules 链接，可从任意工作目录调用：

```bash
node harness-plugins/dsh/dsh-ra2yr-agent/build.mjs typecheck --dsh-root "$DSH_ROOT"
node harness-plugins/dsh/dsh-ra2yr-agent/build.mjs build --dsh-root "$DSH_ROOT"
node harness-plugins/dsh/dsh-ra2yr-agent/build.mjs test --dsh-root "$DSH_ROOT"
```

上述路径相对项目根目录；在本包目录也可使用 `npm run build -- --dsh-root "$DSH_ROOT"`，`typecheck` 和 `test` 同理。入口从明确指定的 checkout 读取 tsc、tsdown 和依赖类型；临时 tsconfig 位于本包构建目录，每次只清理自身创建的临时目录。typecheck 检查宿主、浏览器与构建配置，不写生成物；build 产出浏览器与宿主代码；test 先构建再执行 Node 测试。

`lib/` 随包提交，因为 `link:` 安装不会执行构建脚本。首次部署与 HOME 环境加载见[统一部署指引](../../../docs/runtime/setup.md)，DSH 的兼容范围须通过选定版本的构建、测试及实际 Host 验收确认，不能由 `*` 依赖声明推导。

浏览器半边由 `tsdown.config.mjs` 打成 lazy-CJS 包装：banner 里的 `id` 必须逐字等于包名，`clean` 必须保持关闭（`lib/` 里还有 tsc 的产物），`dts` 必须显式关闭。改包名要同步改 banner、`exports` 和 `dsh.client`。
