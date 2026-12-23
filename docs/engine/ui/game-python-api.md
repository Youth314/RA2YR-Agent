# game_python API

`game_python` 为每个 run 启动独立的隔离 worker 执行 Python：只读观察、帧等待、事件与回调、语义命令、UI 原语和只读文档。worker 内可直接访问全局 `game`。

写操作分三层：

- `game.commands.*`：**语义层**，默认使用；负责归属/可见性/边界校验，内部选择 UI 决策路径。
- `game.ui.*`：**原语层**，只做选择、点击、模式、命令等 UI 输入；调试/探索用，日常不推荐。
- `game.debug.*`：旧 proto/native 路径，默认不挂载；仅设置 `RA2YR_DEBUG_API=1` 时出现，用于对照排查。

只读数据始终来自 `game.observe.*`，与写路径无关。

## 调用约定

- 坐标一律是地图格 `[x, y]`，不是引擎坐标；`cell` 参数接受二元组或列表。
- `unit_ids`、`building_ids`、`target_id` 使用 `observe.*` 返回的观测 `id`；不要自行构造，也不要跨服务实例或跨对局沿用。
- `commands.*` 与 `ui.*` 返回回执，只表示已派发，效果需要再观测；`submitted=true` 不等于效果已发生。
- 写命令和写 `ui.*` 返回 `submitted/executed/changed/reason/dropped/details`。`submitted` 和 `executed` 是命令层回执；命令**不观察效果**，所以 `changed` 通常为 `null`，只有前置判断已能确定结果时才给 `false`（如 `no_op`、`rejected`）。需要确认效果时由调用方查询状态。不再使用公有 `outcome`。
- `commands.*` 通常在内部设置选中集，不依赖调用前选了什么；`repair/sell` 会切换显示模式，结束后清空选中集。
- 地图点击类 `commands.*` 在命令入口统一右键并等待 5 帧，清掉选中、维修/变卖/信标/路径和待放置建筑；`produce/pause/resume/cancel`、`beacon_text` 与所有 `ui.*` 不重置。
- 写命令只提交，不等待效果。绝大多数操作至少需要 1 帧才能在 `observe` 中看到变化；生产、放置、信标、资金等通常要等 15–30 帧。同帧读到的仍是旧值，先 `clock.wait_frames(...)` 再查询。
- `commands.attack/force_attack/stop/deploy` 的 `objects` 可为单位或建筑；`move/attack_move/guard/scatter/enter/path` 只接受单位。
- `type` 取自 `observe.list_buildable` 或 `observe.production_state`，按类型标识或名称填写。

## 运行、超时与写入租约

- 每个 run 使用独立 worker，命名空间只在本次 run 内有效；需要保留的状态写进工作区文件或会话级状态（编组、订阅、回调注册）。
- 同一席位可并行运行多个脚本：model run（`game_python` / `game_python_start`）最多 4 个，回调 run 最多 2 个；model 超限返回 `run_limit`，不排队。不同 run 之间共享引擎状态，服务端按席位串行化对引擎的即时读取和命令调用；`clock.wait_frames` 的显式等待不占该串行锁，因此一个 run 等帧时其他 run 仍可读或写。写入租约（见下）继续协调多个写流程。
- DSH 适配器：`timeout_s` 是**前台等待预算**（默认 120，范围 1–600），到期后脚本转为后台作业并返回 job id，不会被杀；`run_in_background=true` 立即返回 job id。用 `job_output`/`job_kill`/`job_list` 收作业。原始同步 `game_python` 工具（非 DSH 客户端）每次调用最多等 30s（可到 120s），超时才终止该 run 的 worker。
- 每个 model 脚本有 30 分钟硬上限；到点杀 worker，`status=timeout`。
- 活动 run 所在席位的游戏进程停止（关窗口、崩溃、停局）或对局结束会取消全部活动 run：`status=cancelled`，`exception.message` 带原因（如 `the game stopped`）。运行刚开始时游戏本就不在运行（只读文档）不会触发取消。
- 输出按块流式返回，有界；旧块被淘汰后 `lost=true`，不补偿、不重放。`eof=true` 表示脚本已结束。
- 取消、硬上限和 worker 崩溃都会终止该 run 的 worker；只有 `print` 到 stdout/stderr 的输出被收集，直接写 `sys.__stdout__` 或 fd 1 会破坏 worker 协议。
- 写命令和写 `ui.*` 需要该席位的**写入租约**；读不加锁。单个写调用自动取放租约，`game.exclusive(timeout=2.0)` 在块内跨多个 `game.*` 调用持有租约；适配器的 `exclusive=true` 让整个 run 持有租约（默认 `false`）。租约只隔离同一席位的 Python 写者，不冻结游戏；读-决策-写之间状态仍会变化。租约被占用时写回执返回 `reason=seat_busy`（`game.exclusive()` 则抛 `SeatBusy`）；租约被 poison（在途写无法确认结束）后，后续写操作返回 `seat_closed`，读取和事件/回调仍可继续，需要用户重启对局恢复写入。取消 run 时会等待已经开始且可能写入的 RPC 完成或到达其超时，再决定是否 poison。
- 可能已经产生的副作用不要自动重试：超时/取消时 `last_call_may_have_submitted` 为 true。
- RPC 调用失败在脚本内抛出 `RpcCallError`（`RuntimeError` 子类），异常带 `method`、`rpc_id`、`error_type`、`code`、`phase`、`may_have_submitted`、`retryable` 属性，消息中也包含这些信息。`phase`：`not_sent` 表示调用未交给游戏，`sent_unknown` 表示请求可能已到达游戏但结果未知，`rejected` 表示引擎明确拒绝。`may_have_submitted=true` 或 `submitted="unknown"` 时不要自动重试；`seat_busy`、`not_sent`、`game_not_running` 可安全重试。运行级 `RpcTimeout` 的 `exception` 也带 `method`、`rpc_id`、`phase`、`may_have_submitted`、`retryable`。
- 错误区分：没有绑定席位时 `game.*` 报 `no game seat is bound ...`；已绑定但游戏进程不在运行或已崩溃时，读调用报 `game_not_running`，写调用回执 `reason=game_not_running`（连接被重置的写调用仍按 `transport_unknown` 表示可能已提交）。遇到这两种情况都要请用户重新启动对局并重新 `connect_seat`。

## 文档与能力

- `docs.list() -> list`：列出可只读查阅的文档
- `docs.read(name) -> dict`：读取一份文档的全文（只读，没有写接口）
- `capabilities() -> list[dict]`：返回本工具暴露的方法表
- `exclusive(timeout=2.0) -> contextmanager`：独占该席位的写入租约，覆盖块内多个 `game.*` 调用；拿不到时抛 `SeatBusy`
- `notify(message, data=None, urgent=False) -> dict`：主动向模型发通知。普通通知在模型空闲时唤醒模型，忙碌时按宿主策略排队或送入；`urgent=True` 请求宿主立即提醒（当前 DSH 宿主会取消当前模型回合并立即投递，可能打断进行中的工具调用），只用于真正紧急的事件；通知发送后不等待模型处理。

## 对局准备信息

- `match_info() -> dict`：读取准备阶段固化的本局信息；绑定席位后即可调用，不要求进入 `in_game`。返回 `schema`、`source`、`match_id`、`local_seat`、`options`、`map`、`players`。数据来自实际准备结果，不是调用时读取当前配置；未绑定席位或没有已注册对局时调用失败。
- `options` 是生效的本局 spawn 选项，布尔值为 JSON 布尔值，并包含 `seed`；玩家相关的 `name`/`color` 与旧字段 `ai_players`/`ai_difficulty` 不在这层，参与者见 `players`。`options.game_speed` 使用玩家口径的 0–6 档位（数值越大越快），spawn.ini 原值在 `options.game_speed_raw`（0–6，数值越大越慢）。
- `map` 包含 `name`、`theater`、`min_players`、`max_players`、`starting_waypoints`、`sha256`（准备后地图文件的实际哈希），缺失值为 `null` 或空列表。地图尺寸与格坐标仍从 `observe.map_cells` 获取。
- `players` 只列出非空槽位，按准备配置顺序，字段为 `slot`（槽位下标）、`multi_id`（spawner Multi 编号）、`seat_index`（agent 席位下标，电脑为 `null`）、`name`、`type`（`human`/`computer`）、`is_local`、`country`（0–9）、`country_id`、`team`（初始队伍；之后可能因结盟变化）、`color`（lobby 颜色下标）、`start_waypoint`、`difficulty`（仅电脑：0=困难、1=普通、2=简单；人类为 `null`）、`house_id`。`human` 表示准备配置中的人类席位，不区分真人或其他 agent；电脑名字由游戏生成，准备阶段为 `null`，进入对局后从 `game_info()` 获取；`start_waypoint` 若不在 `map.starting_waypoints` 中，spawner 会省略该位置并由游戏自行选择；`house_id` 当前为 `null`，进局后以 `game_info()` 的玩家行为准。

`options` 各键的含义：

| 键 | 含义 |
| --- | --- |
| `credits` | 起始资金 |
| `unit_count` | 开局除基地车外赠送的小队总数；由该国基础步兵与坦克组成（盟军 GI+灰熊、苏军动员兵+犀牛坦克、尤里：尤里新兵+狂风坦克），两类单位的具体比例未确认 |
| `game_speed` | 玩家口径的游戏速度 0–6，数值越大越快 |
| `game_speed_raw` | spawn.ini 原始 `GameSpeed` 0–6，数值越大越慢；仅用于原值对照 |
| `tech_level` | 科技等级上限 |
| `seed` | 随机种子；固定后的完整复现范围未确认 |
| `short_game` | 所有建筑被摧毁即判负；不包含驻军的中立建筑、已占领的科技建筑等，具体范围未完全确认 |
| `bases` | 开局基地车是否预先展开；具体 `true`/`false` 表现待实机确认 |
| `mcv_redeploy` | 基地展开后是否可收起；开启时选中基地并下达移动命令会收起为基地车 |
| `build_off_ally` | 是否允许在盟友建筑旁建造 |
| `crates` | 地图是否生成箱子 |
| `multi_engineer` | 特殊工程师机制：关闭时单个工程师即可立即占领敌建筑；开启时工程师进入只使建筑掉血，需要多个工程师才能占领；具体细节未确认 |
| `superweapons` | 是否启用六种阵营可建造超武（铁幕、核弹、超时空、闪电风暴、基因突变器、心灵控制器）；伞兵、电力护盾等支援技能不是此处所说的超武 |
| `harvester_truce` | 疑似已废弃；原始意图是开启后电脑 AI 不自动攻击矿车，不代表矿车无敌；当前是否生效未确认 |
| `bridge_destroy` | 桥梁是否可被摧毁 |
| `allies_allowed` | 是否允许更改结盟；关闭时既不能结盟，也不能解除已有结盟 |

## 事件回调

- `callbacks.register(name, file, types=None, where=None, cooldown_frames=0, timeout_s=30) -> dict`：注册会话级事件回调。`file` 是工作区内已存在的脚本；`types`/`where`/`cooldown_frames` 的匹配规则与 `events.subscribe` 相同。事件命中时服务端在独立 worker 中运行脚本，脚本可用完整的 `game` API（写操作走席位写入租约、可 `game.notify` 唤醒模型，必要时传 `urgent=True`），触发事件在全局变量 `event`（`{event, frame, data, interrupt}`），回调名在全局变量 `callback`。默认超时 30 秒、硬上限 5 分钟。
- `callbacks.unregister(name) -> dict`：取消回调。
- `callbacks.list() -> list`：列出回调配置及 `running`/`pending`/`run_id`/`dropped`/`replaced`/`last` 状态。
- `callbacks.last(name=None) -> dict`：查看一个或全部回调最近一次运行的事件、`run_id`、`status`、`exception`、起止时间、`duration_ms`、`stdout_tail` 与 `stderr_tail`。两个尾部字段各保留最近 4096 字符，即使运行超时或失败也保存已打印的输出，便于排查；完整输出仍由运行句柄流式读取。

同一回调同时最多 1 个运行、1 个待运行；运行期间到来的新事件覆盖待运行事件（计入 `replaced`）。每个会话最多 8 个待运行回调，超限事件丢弃并计入 `dropped`。回调失败或超时只记在 `last`，不影响其他 run。注册跨 `connect_seat`/换席保留，待运行事件在绑定变化或停局时清空。回调注册可在无席位或对局未开始时调用；事件订阅与回调注册应在 `connect_seat` 前完成，把注册逻辑保存在工作区脚本中，在准备阶段用 `game_python(file=...)` 执行。注册状态只在 MCP 服务进程内按会话保存，MCP 重启或新会话后需要重跑该脚本；回调脚本内容在每次命中时重新读取。

## 观察

- `observe.units(**filters) -> dict`：查询已观测单位；返回 `units` 与 `frame`。filters：`id`、`type_name`、`owner`（`self`，或玩家编号及其纯数字字符串）、`visible`、`fields`；取交集。`mission`、`veterancy` 是整数（旧 MCP 工具曾返回 `{value,name}`，两边不通用）：

  | 字段 | 值 |
  | --- | --- |
  | `veterancy` | `0=RECRUIT`, `1=VETERAN`, `2=ELITE`, `-1/None=未知` |
  | `mission` | `-1=NONE`, `0=SLEEP`, `1=ATTACK`, `2=MOVE`, `3=QUEUED_MOVE`, `4=RETREAT`, `5=GUARD`, `6=STICKY`, `7=ENTER`, `8=CAPTURE`, `9=EATEN`, `10=HARVEST`, `11=AREA_GUARD`, `12=RETURN`, `13=STOP`, `14=AMBUSH`, `15=HUNT`, `16=UNLOAD`, `17=SABOTAGE`, `18=CONSTRUCTION`, `19=SELLING`, `20=REPAIR`, `21=RESCUE`, `22=MISSILE`, `23=HARMLESS`, `24=OPEN`, `25=PATROL`, `26=PARADROP_APPROACH`, `27=PARADROP_OVERFLY`, `28=WAIT`, `29=ATTACK_MOVE`, `30=SPYPLANE_APPROACH`, `31=SPYPLANE_OVERFLY` |

  默认字段为 `id/type_id/type_name/type_name_zh/is_mine/health/position`；`mission` **不默认**，未请求时为 `None`，不能解释成“没有任务”。`fields=["*"]` 返回全部字段；显式字段会自动补 `id/visible/observed_frame`。

  `deployed` 对步兵来自 `SequenceAnim` 27–30（Deploy/Deployed/DeployedFire/DeployedIdle），不使用 YRpp 虚函数。`weapon` 只对多炮塔/盖特类等会切换武器槽的单位有意义；GI 等单位返回 `None` 是正常的“不适用”，不是没有武器。`target` 只在引擎记录了当前攻击目标时出现，`None` 表示未知/没有目标，不等于“不会攻击”。
公开 `id` 是随机不透明句柄，不是引擎 `UniqueID`；对象查询默认使用引擎侧可见对象 diff，断档/重连/帧回退时自动回退全量快照；命令涉及的玩家经济、信标、工厂等元数据仍走全量刷新。

- `observe.buildings(**filters) -> dict`：查询已观测建筑；返回 `buildings` 与 `frame`。filters 同 `observe.units`。建筑行含 `can_be_primary_factory`（该类型是否能领导产线：生产建筑或基地车/建造厂）与 `is_primary_factory`（当前是否已是主工厂）。
- **可见性语义**：`observe.units` 与 `observe.buildings` 返回**当前可见**的对象，不是全知列表或历史账本。己方（当前玩家）存活、在地图上且非 limbo 的单位和建筑始终返回，`visible=true`，不受黑幕/可见性位图滞后或缺失影响。其余对象因迷雾、离开视野或其他原因从结果中消失，只说明当前不可见，不代表被摧毁；服务端不保留历史对象，模型需要历史建筑/单位记录时应在工作区自行保存。确认摧毁以相应事件和后续观察为准，不要把“查询结果里没有”当作摧毁。
- `observe.game_info() -> dict`：返回 `stage`、`frame`、`game_mode`、`players[]`、`unavailable_fields` 与结算后的 `match_scores`。`stage` 数值：`0`=无对局，`1`=加载中，`2`=对局中（`in_game`），`3`=退出中。玩家项含 `house_id`、`name`、`country_id`、`alive`、`defeated`、`current_player`、`start_credits`、`is_human_player`、`color`、`color_scheme`、`superweapons`；`superweapons` 在玩家行内，不在这层。地图名、地图尺寸与出生点不在其中（`unavailable_fields` 会列出）；地图尺寸用 `observe.map_cells` 返回的 `map` 获取。
- `observe.player_state() -> dict`：当前玩家的身份、资金、电力与信标（`slot` 用于删除或改字）。
- `observe.production_state() -> dict`：按侧边栏顺序返回六条产线；`has_factory` 只表示该产线是否设置了主工厂指针，**不是产线可用性**；`current` 是在产物品，`queue` 是后续队列，`ready_to_place` 表示建筑已完工等待放置。该投影按主工厂指针归线，主工厂指针为空时可能漏掉实际产线；`ready_to_place` 也可能比 `building_ready_to_place` 事件晚一帧。需要可靠状态时用 `observe.production_status(type)`。
- `observe.production_status(type) -> dict`：按类型扫描己方工厂，返回 `current`、`factory_current`、`is_current`、`queued`、`total`、`paused`、`on_hold`、`ready_to_place`、`listed`，不依赖主工厂指针。`paused` 按引擎的 suspended 标志判断，包含“队列存在但 current 为空”的暂停状态。`listed=false` 表示该类型不在本玩家当前的可建造列表中（名字写错、前置/科技等级未满足，或永久不可造）；此时不抛错，其余字段为“没有产线”的空值。类型名有歧义（同时匹配多个 `type_id`）仍然抛错。
- `observe.list_buildable(**filters) -> dict`：可建造类型及可用状态；filters：`include_unavailable`、`kind`、`line`、`fields`。`fields` 只筛选 `items[]` 的 `type_id/type_name/kind/line/cost/tech_level/available`，默认全部；`house_unique_id/buildable/returned` 始终保留。
- `groups.set(name, unit_ids) -> dict`：把一个名称绑定到一组己方单位（`name` 1–32 字符，最多 50 个成员）；只保存映射，不改动单位。
- `groups.query() -> dict`：列出会话里的编组，每个成员带当前状态（`active` 等），失效成员不会自动移除。
- `groups.clear(name) -> dict`：删除编组；`cleared=false` 表示原本就没有这个名称。

- `observe.map_cells(x, y, width=1, height=1, fields=None) -> dict`：读取矩形地图区域，一次最多 1024 格；`fields` 省略时返回 `land_type`、`shrouded`、`visible`。结果始终带 `map: {width, height}`（整张地图尺寸，用 `observe.map_cells(0, 0)` 即可取得）。`land_type` 是引擎地形枚举：`0`=clear、`1`=road、`2`=water、`3`=rock、`4`=wall、`5`=tiberium（矿石）、`6`=beach、`7`=rough、`8`=ice、`9`=railroad、`10`=tunnel、`11`=weeds。`shrouded=true` 的格子其余字段为 `None`（未知，不是 0）；需要侦察后再查。
- `observe.building_footprint(id) -> dict`：返回该建筑实际占用的地图格 `cells`，来自引擎快照的逐格对象链表（含朝向/非对称占地）；只含当前快照可见或已探索的格子。
- `observe.place_query(type, cells) -> dict`：引擎的放置预检，`cells` 是**点击格**；内部换算成 foundation 左上角再检查。返回 `legal` 候选格和逐格 `verdicts`（`proximity`、`proximity_extra`、`can_place`、整块 `reason` 与整块占地的 `cells`：每格 `green`、`shrouded`、`can_exist`、`reason`）。`legal` 要求三项全真；`cells` 只表示预览色块，不包含 `can_place`；`can_exist` 是引擎逐格 `CanThisExistHere` 判定（对象、覆盖物/墙、斜坡、地形可建）；`proximity=false`（超出建造范围）时不返回 `cells`，`reason` 为 `out_of_range`。一次最多 1024 格；地图外的格子固定三项 false，不会算 legal。它仍是**预检，不是最终保证**：最终以 `commands.place` 的引擎点击结果为准。

`fields` 省略时返回精简字段，`fields=["*"]` 返回全部字段且不能与其他字段混用；显式指定字段时自动补上 `id`、`visible`、`observed_frame`。对象离开可见集合后公开 ID 退休，`visible=false` 查询不再返回该行；进出运输/离图对象保留为 `unobserved`，以便分组恢复。

## 地图图像

- `map.render(mode="live", layers=None, bounds=None, cell_size=None, colors=None, items=None, name=None, background=None, rules=None) -> dict`：把当前席位的实时可见地图或准备地图写为工作区 PNG，返回相对路径和像素/颜色元数据。完整参数、图层、字段规则、颜色、限制和错误见[地图图像渲染](map-render.md)。实时模式要求进入 `in_game` 并在同一帧取出地图格与可见对象；`mode="static"` 只要求绑定席位，默认读取准备地图的内嵌预览，也可绘制解析出的预置建筑、单位、起点和按字段筛选的瓦片/overlay。`rules` 可以在实时或静态格网图上按 cell/对象字段筛选，并自行指定颜色、图层和图例键。渲染不会下标或等待游戏操作，不占写租约；不提供逐格绘图原语或文字/矢量绘制。输出固定在 `visual/maps/<match_id>/`，准备地图复制在 `inputs/maps/<sha256>.map`；返回路径用 `read_image` 查看。地图不可用、预览缺失或输出达到限额时返回不可用错误；参数或范围不合法时为 `invalid_arguments`。静态文本模式不把瓦片索引转换为完整地形语义颜色，也不包含黑幕；完整对局前瓦片贴图渲染不在首版范围内。

## 语义命令

### 单位与防御建筑

本节的命令都接受二选一的成员来源：`unit_ids`（`observe.units` 得到的公开 id）或 `group`（`groups.set` 保存的会话编组名）。两者必须且只能提供一个；编组成员在下令时重新解析，失效成员计入回执的 `dropped`。编组存在服务端的席位对象上，不在 `game_python` worker 里：worker 超时、`reset`、空闲回收都不丢编组，`connect_seat` 重新绑定同一席位也不清；新对局（新席位对象）或服务端进程重启后才需要重新 `groups.set`。

- `commands.move(unit_ids | group, cell) -> dict`：移动到地图格
- `commands.force_move(unit_ids | group, cell=None, target_id=None) -> dict`：强制移动（Alt），目标可为地图格或对象
- `commands.attack(unit_ids | group, target_id) -> dict`：攻击目标对象；防御建筑同样适用
- `commands.force_attack(objects, cell=None, target_id=None) -> dict`：强制攻击（Ctrl）；`cell` 与 `target_id` 二选一
- `commands.attack_move(unit_ids, cell) -> dict`：攻击移动（Ctrl+Shift）
- 组命令（`move/attack/attack_move/guard/force_*`）在派发前剔除已消失成员；全部消失返回 `submitted="none"`、`executed="none"`、`reason="members_missing"` 与 `dropped`，命令层不自动重试。
- `commands.guard(unit_ids, cell=None, target_id=None) -> dict`：守卫区域（`cell`）或目标（`target_id`）
- `commands.stop(objects) -> dict`：S 命令，停止并恢复自动索敌。矿车等自带 AI 的单位会立刻重新接回自己的任务（矿车回 `HARVEST`），`stop` 对它们通常不可持续，属于引擎行为。
- `commands.deploy(objects) -> dict`：D 命令；单位部署/收起、运输卸载、建筑撤驻军。载具卸载只有在载具静止时才生效，移动中执行会无效（游戏机制）
- `commands.scatter(objects) -> dict`：散开
- `commands.enter(unit_ids, target_id) -> dict`：选中单位后点击目标；占领、渗透、维修、进入统一由引擎判定
- `commands.path(unit_ids, points, loop=False) -> dict`：路径/巡逻，**至少两个点**；只有一个目的地时用 `commands.move`。每个点可以是 `(x, y)`、`{"target": id}` 或带 `mode` 的映射，`mode` 为 `move`、`attack`、`attack_move`、`force_move`、`force_attack`。对象目标可以出现在多个点，执行到该步时按稳定引擎身份重新解析；对象已死则该步失败并返回 `partial`。对象目标支持 `force_attack`（Ctrl 攻击）和 `force_move`（Alt 点击，可碾压步兵）；`force_attack` 指向地面（包括矿石等可破坏覆盖物）时必须是最后一个点

### 路径点上限与原生检查

`commands.path` 在派发前通过原生 `UiWaypointCheck` 读取当前 House 的规划路径状态，不硬编码上限。每条路径的上限是 `RulesClass::MaxWaypointPathLength`（原版 `[General]` 默认 15，可由规则修改）；每个 House 有 12 个 `HouseClass::PlanningPaths` 槽，因此默认单玩家最多 12 条规划路径、180 个待执行点。成环巡逻要在上限内留出一个闭合点，原版默认最多 14 个点（路径满 15 点时 `LoopWaypointPath` 也会被引擎拒绝）。游戏在手动操作超过上限时会显示原生提示；`commands.path` 在派发前用同一组限制拒绝超限请求，不点击地图：`submitted="none"`、`executed="none"`、`changed=false`、`reason="waypoint_limit"`，`details.message` 说明原因，`details.waypoint_check` 是派发前的原生状态，另附 `requested_points` 与 `requested_loop`。成功回执同样在 `details.waypoint_check` 带这份派发前状态。

`details.waypoint_check` 字段：

- `max_points`：当前 `MaxWaypointPathLength`；
- `planning_path_limit`：每 House 规划路径槽数（12）；
- `used_paths` / `free_paths`：已有非空路径与可供新路径使用的槽数；
- `selected_path_index` / `selected_path_points` / `selected_path_current_index`：当前选中路径的下标、点数与当前点下标；
- `selected_can_add`：原生检查（点数低于上限且路径未处于循环跟随状态）的结果；
- `can_start_path`：至少有一个空槽且规则允许至少一个点时为 true。

`ui.path_loop` 也经过原生检查：当前路径已满或已有活动路径点时会失败并返回 `reason="step_failed"`，不绕过引擎限制。原始 `ui.sequence` 的逐点点击仍按游戏自身行为处理；需要边界检查时使用 `commands.path`。

### 建筑

- `commands.repair(building_ids, on=True) -> dict`：设置维修状态；进入维修模式逐座点击，只点击当前状态与目标不同的建筑
- `commands.sell(building_ids) -> dict`：批量变卖建筑（进入变卖模式逐座点击）。变卖有动画，建筑消失和退款到账通常要等约 80 帧；回执只表示提交。
- `commands.set_rally(building_id, cell) -> dict`：设置建筑集结点
- `commands.primary(building_id) -> dict`：设主工厂；只有 `can_be_primary_factory=true` 的建筑（生产建筑或建造厂）可以设置，其他类型返回 `submitted="none"`、`reason="rejected"`；已经是主工厂时返回 `submitted="none"`、`executed="none"`、`reason="no_op"`，不点击。
- `commands.redeploy(building_id, cell) -> dict`：选中基地车后点击目标格，收起并移动
- `commands.deploy` 已覆盖建筑撤驻军，不再单独提供 `unload` 方法

### 生产与放置

- `commands.produce(type, count=1) -> dict`：左键点击侧栏 cameo `count` 次，**每次点击间隔 1 帧**；回执带 `requested`、`accepted`（cameo 接受了多少次点击，不是“已经开始生产”）、`line`、`type`。只返回提交回执，不等待或轮询生产结果；需要确认时由调用方查询 `observe.production_status`。
- `commands.pause(type) -> dict`：右键**当前项** cameo 一次，暂停该产线，进度保留。产线按工厂出口共享（所有兵营共用一个出口、所有重工共用一个出口……），所以暂停会阻塞同工厂的其他排队类型。已就绪的建筑**拒绝**（`not_ready`）：引擎里对就绪建筑右键是取消并退款，不是暂停。已暂停返回 `no_op`。
- `commands.resume(type) -> dict`：左键一次恢复；只恢复，不增加生产数量。未暂停或已就绪时拒绝。
- `commands.cancel(type) -> dict`：**整条产线取消**。就绪建筑用一次右键取消并退款；否则先右键暂停（若在跑），等 2 帧再 Shift+右键（引擎只接受暂停状态下的 Shift+右键）。只返回提交回执，不等待或轮询结果；需要确认时查询 `observe.production_status`。
- `commands.dequeue(type, count=1) -> dict`：去掉 `count` 个**排队中的该类型**，不动正在生产的那一项。引擎的右键分支按“点击的 cameo 是否挂在工厂上”决定动作（`FUN_006aad00`）：挂在工厂上的入口（正在生产的那一项）右键是 `Suspend`（0xF），只在队列里、没有工厂入口的类型右键是 `Abandon`（0x10），所以：

  - 目标类型**只在排队**：直接右键 `count` 次，每次减一个，不需要暂停；
  - 目标类型**正在生产**且产线在跑：先右键暂停（`paused=true`），再右键减队列，最后左键恢复（`resumed=true`）；
  - `removed = min(count, queued)`，`queued=0` 时直接 `no_op`，因此不会误点成“取消并退款当前项”。

  产线操作的完整手势：正在生产的项在跑时右键 = 暂停；已暂停（或建筑已就绪）时右键 = 取消并退款；排队中的类型右键 = 直接减一个；Shift+右键（暂停或就绪）= 整条取消。需要其他组合时用原始 `ui.sidebar_cameo(..., right_click=True, shift=...)`。
- `commands.place(type, cell) -> dict`：命令入口右键清理旧模式 → 点 READY 图标 → 点击目标格，由引擎最终判定；不再内部调用 `place_query`，也不等待观察结果。是否真正放置成功由调用方查询 `production_status` 或建筑状态确认。

### 超武与信标

- `commands.fire(index, cell=None, target_id=None) -> dict`：发射超武；`index` 是 `observe.game_info` 里当前玩家 `superweapons` 的 `type`。必须先确认该类型已授予且 `charged=true`，否则拒绝；`cell` 与 `target_id` 二选一。只返回提交回执，不轮询充能；效果由调用方查询。超时空（序号 3/4）请改用 `commands.chronosphere`。
- `commands.chronosphere(source, target) -> dict`：两段式 UI：切到超武页 → 点 Chronosphere cameo → 点源格 → 点目标格；源格与目标格必须不同、都在地图内。返回提交回执；第二段进入后失败可能已消耗充能，不能重试。
- `commands.beacon_place(cell) -> dict`：开信标模式、点击、关模式。同一格已有信标（含己方/盟友）时直接拒绝，返回可读的 `beacon_occupied`（next_action=`choose_cell`），避免同格多信标无法按 slot 编辑
- `commands.beacon_remove(slot=None, cell=None) -> dict`：选中信标后按 Delete；同格多信标必须传 `slot`
- `commands.beacon_text(text, slot=None, cell=None) -> dict`：设置信标文本；这是显式保留的 native 例外

## UI 原语

- `ui.select(*object_ids) -> dict`：设置精确选中集
- `ui.click(cell, object_id=None) -> dict`：左键点击地图格；给 `object_id` 时点击该对象
- `ui.click_object(object_id, cell) -> dict`：带显式 cell 的左键点对象
- `ui.set_mode(mode, on) -> dict`：切换显示模式，`mode` 为 `repair` / `sell` / `waypoint` / `beacon`
- `ui.command(name, wwkey=0) -> dict`：执行 UI 命令，如 `StopObject` / `DeployObject` / `ScatterObject` / `Delete`
- `ui.sidebar_tab(tab) -> dict`：切换侧栏页签。`tab` 可写名字 `buildings` / `armory` / `infantry` / `vehicles`，也兼容旧的 `0..3`；别名 `structures`→buildings、`defenses`→armory、`units`→vehicles。
- `ui.sidebar_cameos(tab, all_pages=False) -> list`：列出页签上的 cameo，格式 `"type:index"`：`type` 是 AbstractType，`index` 是该类型的 array_index；用于拼 `ui.sidebar_cameo` 的参数。默认只列当前滚动到的那一页；`all_pages=True` 列出该页签的全部建造项（页签的 cameo 槽位不够显示全部条目时会翻页）。中文手册把四个页签称作“建筑 / 兵营（Armory）/ 步兵 / 车辆”，这里以英文手册为准，分类仅供提示。
- `ui.sidebar_cameo(tab, item_type, item_index, right_click=False, shift=False) -> dict`：点击 cameo；`tab` 同上。目标不在当前页时，命令先把页签滚到目标条目所在页再点击，所以不需要调用方自己翻页。
- `ui.right_click() -> dict`：右键
- `ui.superweapon_click(index, cell, target_id=None) -> dict`：超武点击
- `ui.beacon_place(cell) -> dict` / `ui.beacon_select(cell) -> dict` / `ui.beacon_delete() -> dict`：信标原语
- `ui.path_loop(cell) -> dict`：闭合路径节点；受当前路径点上限和原生活动状态检查约束
- `ui.area_guard(cell) -> dict`：Ctrl+Alt 区域守卫点击
- `ui.sequence(operations) -> dict`：一次 UI 序列

原语层不做归属、就绪、边界等业务校验；这些由 `commands.*` 负责。

## 调试路径

`game.debug` 仅在 `RA2YR_DEBUG_API=1` 时挂载，包含旧 `orders.*`、`production.*`、`buildings.*`、`beacons.*`、`superweapon.*`。这些是 proto/native 路径，不写进日常文档，也不应用于验证 UI 语义。

## 事件与时钟

- `events.subscribe(name, types=None, where=None, cooldown_frames=0, wake=True) -> dict`：`name` 是本地订阅名；`types` 过滤事件名；`where` 按事件 `data` 字段等值过滤；命中后以 `game_event` 通知送达，含 `event`、`frame`、`data`、`interrupt`、`id`。`wake=False` 只更新订阅冷却、不通知，仍可用 `events.poll` 读取。
  订阅、静音和会话事件账本都在 MCP 服务进程内、按调用会话（DSH 会话标识）保存，不在 `game_python` worker 里：run 结束、worker 回收不清它们。订阅和静音是会话级的，跨 `connect_seat`、换席与对局保留；事件账本属于具体席位/对局，绑定或换席时清空，不补旧事件。新会话或服务端进程重启从头开始，需要重新执行保存了订阅语句的工作区脚本；可在 `connect_seat` 前用 `game_python(file=...)` 执行。`events.*` 不要求绑定席位或进入对局，可在 `connect_seat` 之前调用。
- `events.unsubscribe(name) -> dict`：取消订阅
- `events.list() -> list`：列出当前订阅
- `events.poll(after_id=0, limit=100, types=None, where=None) -> dict`：读取该席位最近事件，返回 `events`、`latest_id`、`next_after_id`、`first_id`、`gap`、`dropped`；不会唤醒模型。每个席位独立编号，容量有界。

  每条记录为 `{id, event, frame, data, interrupt, perception?}`。`perception` 是 `[{"key": "EVA_..."}]` 形式的列表，可以有多条也可以为空，只表示“这条事实对应哪条 EVA 提示”，不是事实来源，也不表示 EVA 已经播放。只有配置了 EVA 映射的事件才带 `perception`：`unit_lost`、`building_under_attack`、`harvester_under_attack`、`player_defeated`、`building_ready_to_place`、`low_power`、`insufficient_funds`、`superweapon_ready`、`superweapon_launched`、`superweapon_detected`、`building_captured`、`building_infiltrated`、`building_sold`、`unit_promoted`、`match_outcome`、`match_ended`。`unit_ready`、`building_destroyed`、`radar_event`、`superweapon_activated`、`match_loading`、`match_started`、`event_stream_gap`、`event_stream_resync_required` 都没有 `perception`。
- `superweapon_detected` 仅对敌方非盟友的六种 HUD 超武建筑（核弹井 `sw_type=0`、铁幕 `1`、闪电风暴 `2`、超时空 `3`、心灵控制器 `7`、基因突变器 `9`）完工时产生，带 `owner_house_id`、`type_id`、`type_name`、`cell_x`、`cell_y`、`sw_type`、`list_index`。携带支援技能或其它 `SuperWeapon` 槽位的建筑（如科技机场、作战实验室）不产生该事件；超武实际落点仍需看 `radar_event` 或后续状态。
- `events.mute(name, on=True) -> dict`：按事件名或默认通知名静音；事件仍入账本，只是不产生通知。
- `events.list_mutes() -> list`：列出静音名。
- `clock.current_frame() -> dict`：轻量读取引擎当前帧，只读 `Unsorted::CurrentFrame`，不投影对象/地图；用于判断快照陈旧度。
- connect_seat 入口文件：会话工作区根目录的 `on_connect_seat.py` 在每次 `connect_seat` 成功后由服务端自动执行一次（在该会话的 worker 里，等同 `file="on_connect_seat.py"`，同步 run，10 秒超时；新会话、重绑和换席都会执行）。它用于依赖已绑定席位或对局状态的轻量、幂等初始化；事件订阅与回调注册应在 `connect_seat` 前用工作区脚本完成（见上），同名订阅会覆盖。文件不存在则跳过。结果在 `connect_seat` 响应的 `on_connect_seat` 字段：`{"ran": false}`，或 `{"ran": true, "status": "ok"}` / `{"ran": true, "status": "error", "error": "..."}`；加载失败不影响绑定。它是同步 run，保持短小；长流程等事件唤醒后再用 `game_python` 执行。
- `clock.wait_frames(count, timeout=None) -> int`：等待帧推进并返回到达的帧号；超时抛 `TimeoutError`，不发送游戏操作。长等待务必传 `timeout`，避免在帧源短暂不可用时长时间阻塞；长轮询要显式传 `timeout_s`（DSH 后台作业不受前台等待预算限制）。等待可能因三种原因抛 `FrameWaitCancelled` 子类：调用方 `cancel` 为 `wait_cancelled`，席位/帧源关闭为 `wait_interrupted`，明确的对局生命周期变化（match 加载/开始/结束或席位重启）重置帧时钟为 `frame_clock_reset`；同一局内的单次帧号回退不会冒充新对局或重置等待目标。

## 规则

- 脚本用 `print` 输出结果；工具结果的 `stdout` 是文本，裸表达式不会返回；
- `code` 与 `file` 二选一；`file` 是工作区相对路径；
- `helpers/` 与 `lib/` 在存在时加入 `sys.path`，可 `from your_module import ...`；
- 每个 run 使用独立 worker，命名空间只在本次运行内有效；取消/硬上限/崩溃会终止该 run 的 worker；前台等待预算到期只是转后台，不杀 worker；
- 只读写工作区内的文件；不访问网络、子进程、系统命令或其他席位；
- 不提供原始 EnginePort、地址、proto 或 Action；
- `docs.*`、`capabilities()`、`events.*` 与 `callbacks.*` 不依赖席位或对局：未 `connect_seat` 或对局未开始时也能读 API 文档、注册/读取事件订阅与回调；`match_info()` 需要绑定席位但不要求进入对局；其他 `game.*` 调用需要已绑定席位并进入 `in_game`，否则抛错（无席位 / `not_in_game`）。
