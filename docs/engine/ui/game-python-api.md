# game_python API

`game_python` 在按席位常驻的隔离 worker 中执行 Python：只读观察、帧等待、事件、语义命令、UI 原语和只读文档。worker 内可直接访问全局 `game`。

写操作分三层：

- `game.commands.*`：**语义层**，默认使用；负责归属/可见性/边界校验，内部选择 UI 决策路径。
- `game.ui.*`：**原语层**，只做选择、点击、模式、命令等 UI 输入；调试/探索用，日常不推荐。
- `game.debug.*`：旧 proto/native 路径，默认不挂载；仅设置 `RA2YR_DEBUG_API=1` 时出现，用于对照排查。

只读数据始终来自 `game.observe.*`，与写路径无关。

## 调用约定

- 坐标一律是地图格 `[x, y]`，不是引擎坐标；`cell` 参数接受二元组或列表。
- `unit_ids`、`building_ids`、`target_id` 使用 `observe.*` 返回的观测 `id`；不要自行构造，也不要跨服务实例或跨对局沿用。
- `commands.*` 与 `ui.*` 返回回执，只表示已派发，效果需要再观测；`submitted=true` 不等于效果已发生。
- `commands.*` 的字段随操作而异：移动/攻击等返回 `submitted/outcome/failed_step/completed_steps/error/as_of_frame/generation/last_action`，成员缺失时带 `dropped`；`stop/deploy/scatter/primary/redeploy/produce/pause/resume/cancel/place/fire/beacon_*` 至少返回 `submitted`，并带 `changed`；`produce` 额外带 `details.requested/observed/line` 和可能的 `warning`。
- `commands.*` 通常在内部设置选中集，不依赖调用前选了什么；`repair/sell` 会切换显示模式，结束后清空选中集。
- 地图点击类 `commands.*` 在命令入口统一右键并等待 5 帧，清掉选中、维修/变卖/信标/路径和待放置建筑；`produce/pause/resume/cancel`、`beacon_text` 与所有 `ui.*` 不重置。
- 写命令只提交，不等待效果。绝大多数操作至少需要 1 帧才能在 `observe` 中看到变化；生产、放置、信标、资金等通常要等 15–30 帧。同帧读到的仍是旧值，先 `clock.wait_frames(...)` 再查询。
- `commands.attack/force_attack/stop/deploy` 的 `objects` 可为单位或建筑；`move/attack_move/guard/scatter/enter/path` 只接受单位。
- `type` 取自 `observe.list_buildable` 或 `observe.production_state`，按类型标识或名称填写。

## 文档与能力

- `docs.list() -> list`：列出可只读查阅的文档
- `docs.read(name) -> dict`：读取一份文档的全文（只读，没有写接口）
- `capabilities() -> list[dict]`：返回本工具暴露的方法表
- `notify(message, data=None) -> dict`：主动向模型发通知

## 观察

- `observe.units(**filters) -> dict`：查询已观测单位；返回 `units` 与 `frame`。filters：`id`、`type_name`、`owner`（`self`，或玩家编号及其纯数字字符串）、`visible`、`fields`；取交集。`mission`、`veterancy` 是整数（旧 MCP 工具曾返回 `{value,name}`，两边不通用）：

  | 字段 | 值 |
  | --- | --- |
  | `veterancy` | `0=RECRUIT`, `1=VETERAN`, `2=ELITE`, `-1/None=未知` |
  | `mission` | `-1=NONE`, `0=SLEEP`, `1=ATTACK`, `2=MOVE`, `3=QUEUED_MOVE`, `4=RETREAT`, `5=GUARD`, `6=STICKY`, `7=ENTER`, `8=CAPTURE`, `9=EATEN`, `10=HARVEST`, `11=AREA_GUARD`, `12=RETURN`, `13=STOP`, `14=AMBUSH`, `15=HUNT`, `16=UNLOAD`, `17=SABOTAGE`, `18=CONSTRUCTION`, `19=SELLING`, `20=REPAIR`, `21=RESCUE`, `22=MISSILE`, `23=HARMLESS`, `24=OPEN`, `25=PATROL`, `26=PARADROP_APPROACH`, `27=PARADROP_OVERFLY`, `28=WAIT`, `29=ATTACK_MOVE`, `30=SPYPLANE_APPROACH`, `31=SPYPLANE_OVERFLY` |

  `deployed` 对步兵来自 `SequenceAnim` 27–30（Deploy/Deployed/DeployedFire/DeployedIdle），不使用 YRpp 虚函数。`weapon` 只对多炮塔/盖特类等会切换武器槽的单位有意义；GI 等单位返回 `None` 是正常的“不适用”，不是没有武器。`target` 只在引擎记录了当前攻击目标时出现，`None` 表示未知/没有目标，不等于“不会攻击”。
公开 `id` 是随机不透明句柄，不是引擎 `UniqueID`；对象查询默认使用引擎侧可见对象 diff，断档/重连/帧回退时自动回退全量快照；命令涉及的玩家经济、信标、工厂等元数据仍走全量刷新。

- `observe.buildings(**filters) -> dict`：查询已观测建筑；返回 `buildings` 与 `frame`。filters 同 `observe.units`。建筑行含 `can_be_primary_factory`（该类型是否能领导产线：生产建筑或基地车/建造厂）与 `is_primary_factory`（当前是否已是主工厂）。
- `observe.game_info() -> dict`：返回 `stage`、`frame`、`game_mode`、`players[]`、`unavailable_fields` 与结算后的 `match_scores`。玩家项含 `house_id`、`name`、`country_id`、`alive`、`defeated`、`current_player`、`start_credits`、`is_human_player`、`color`、`color_scheme`、`superweapons`；`superweapons` 在玩家行内，不在这层。
- `observe.player_state() -> dict`：当前玩家的身份、资金、电力与信标（`slot` 用于删除或改字）。
- `observe.production_state() -> dict`：按侧边栏顺序返回六条产线；`has_factory` 只表示该产线是否设置了主工厂指针，**不是产线可用性**；`current` 是在产物品，`queue` 是后续队列，`ready_to_place` 表示建筑已完工等待放置。该投影按主工厂指针归线，主工厂指针为空时可能漏掉实际产线；`ready_to_place` 也可能比 `building_ready_to_place` 事件晚一帧。需要可靠状态时用 `observe.production_status(type)`。
- `observe.production_status(type) -> dict`：按类型扫描己方工厂，返回 `current`、`factory_current`、`is_current`、`queued`、`total`、`paused`、`on_hold`、`ready_to_place`，不依赖主工厂指针。`paused` 按引擎的 suspended 标志判断，包含“队列存在但 current 为空”的暂停状态。
- `observe.list_buildable(**filters) -> dict`：可建造类型及可用状态；filters：`include_unavailable`、`kind`、`line`。
- `observe.map_cells(x, y, width=1, height=1, fields=None) -> dict`：读取矩形地图区域，一次最多 1024 格；`fields` 省略时返回 `land_type`、`shrouded`、`visible`。
- `observe.building_footprint(id) -> dict`：返回该建筑实际占用的地图格 `cells`，来自引擎快照的逐格对象链表（含朝向/非对称占地）；只含当前快照可见或已探索的格子。
- `observe.place_query(type, cells) -> dict`：引擎的放置预检，`cells` 是**点击格**；内部换算成 foundation 左上角再检查。返回 `legal` 候选格和逐格 `verdicts`（`proximity`、`proximity_extra`、`can_place`、整块 `reason` 与整块占地的 `cells`：每格 `green`、`shrouded`、`can_exist`、`reason`）。`legal` 要求三项全真；`cells` 只表示预览色块，不包含 `can_place`；`can_exist` 是引擎逐格 `CanThisExistHere` 判定（对象、覆盖物/墙、斜坡、地形可建）；`proximity=false`（超出建造范围）时不返回 `cells`，`reason` 为 `out_of_range`。一次最多 1024 格；地图外的格子固定三项 false，不会算 legal。它仍是**预检，不是最终保证**：最终以 `commands.place` 的引擎点击结果为准。

`fields` 省略时返回精简字段，`fields=["*"]` 返回全部字段且不能与其他字段混用；显式指定字段时自动补上 `id`、`visible`、`observed_frame`。对象离开可见集合后公开 ID 退休，`visible=false` 查询不再返回该行；进出运输/离图对象保留为 `unobserved`，以便分组恢复。

## 语义命令

### 单位与防御建筑

- `commands.move(unit_ids, cell) -> dict`：移动到地图格
- `commands.force_move(objects, cell=None, target_id=None) -> dict`：强制移动（Alt），目标可为地图格或对象
- `commands.attack(objects, target_id) -> dict`：攻击目标对象；防御建筑同样适用
- `commands.force_attack(objects, cell=None, target_id=None) -> dict`：强制攻击（Ctrl）；`cell` 与 `target_id` 二选一
- `commands.attack_move(unit_ids, cell) -> dict`：攻击移动（Ctrl+Shift）
- 组命令（`move/attack/attack_move/guard/force_*`）在派发前剔除已消失成员；执行时成员消失会刷新后对幸存者重试一次，返回 `dropped` 且 `outcome:"partial"`；全部消失返回 `outcome:"rejected"`。
- `commands.guard(unit_ids, cell=None, target_id=None) -> dict`：守卫区域（`cell`）或目标（`target_id`）
- `commands.stop(objects) -> dict`：S 命令，停止并恢复自动索敌
- `commands.deploy(objects) -> dict`：D 命令；单位部署/收起、运输卸载、建筑撤驻军。载具卸载只有在载具静止时才生效，移动中执行会无效（游戏机制）
- `commands.scatter(objects) -> dict`：散开
- `commands.enter(unit_ids, target_id) -> dict`：选中单位后点击目标；占领、渗透、维修、进入统一由引擎判定
- `commands.path(unit_ids, points, loop=False) -> dict`：路径/巡逻，**至少两个点**；只有一个目的地时用 `commands.move`。每个点可以是 `(x, y)`、`{"target": id}` 或带 `mode` 的映射，`mode` 为 `move`、`attack`、`attack_move`、`force_move`、`force_attack`。对象目标可以出现在多个点，执行到该步时按稳定引擎身份重新解析；对象已死则该步失败并返回 `partial`。对象目标支持 `force_attack`（Ctrl 攻击）和 `force_move`（Alt 点击，可碾压步兵）；`force_attack` 指向地面（包括矿石等可破坏覆盖物）时必须是最后一个点

### 建筑

- `commands.repair(building_ids, on=True) -> dict`：设置维修状态；进入维修模式逐座点击，只点击当前状态与目标不同的建筑
- `commands.sell(building_ids) -> dict`：批量变卖建筑（进入变卖模式逐座点击）。变卖有动画，建筑消失和退款到账通常要等约 80 帧；回执只表示提交。
- `commands.set_rally(building_id, cell) -> dict`：设置建筑集结点
- `commands.primary(building_id) -> dict`：设主工厂；只有 `can_be_primary_factory=true` 的建筑（生产建筑或建造厂）可以设置，其他类型返回 `submitted:false/outcome:"rejected"` 并说明原因；已经是主工厂时返回 `changed=false` 且不点击，不会取消
- `commands.redeploy(building_id, cell) -> dict`：选中基地车后点击目标格，收起并移动
- `commands.deploy` 已覆盖建筑撤驻军，不再单独提供 `unload` 方法

### 生产与放置

- `commands.produce(type, count=1) -> dict`：左键点击侧栏 cameo `count` 次，**每次点击间隔 1 帧**（同帧连续点击会被引擎 UI 队列丢掉），然后再等待并轮询直到队列连续 3 次不再增长（最多约 40 帧）。`details.observed` 是 `total`（当前 + 队列）的增量，建筑没有队列时也能正确反映；`details.total/current/queued` 给出稳定后的快照。建筑每个页签同时只能有一个，单位队列有上限，超出时游戏可能忽略，`warning` 表示观察到的增量小于请求数量。
- `commands.pause(type) -> dict`：右键一次暂停，进度保留
- `commands.resume(type) -> dict`：左键一次恢复；只恢复，不增加生产数量
- `commands.cancel(type, all=False) -> dict`：`all=True` 会先暂停当前项，再 Shift+右键取消全部（这是游戏要求的手势）；就绪建筑右键取消并退款；在产时右键先暂停、再右键减一个，保持暂停；已暂停时右键减一个。`cancel`/`pause`/`resume` 都会等待并轮询最多约 30 帧再判断；观察不到变化时返回 `outcome:"unknown"`、`changed:null`，只表示“已提交但未确认”，不是失败。需要确认效果时，调用方隔若干帧再查 `production_status`
- `commands.place(type, cell) -> dict`：先跑 `observe.place_query` 作为 `details.precheck` 提示，但**不据此阻断**；命令入口已右键退出旧模式 → 点 READY 图标 → 点击目标格，由引擎决定。成功后以生产队列变化判断（`total` 下降或 `ready_to_place` 变 false），建筑出现只作辅助；引擎拒绝时保留放置模式，可用 `ui.right_click()` 取消后换格。若等待期间观测通道不可用，返回 `placed=null`、`outcome=unknown`，不要重发。

### 超武与信标

- `commands.fire(index, cell=None, target_id=None) -> dict`：发射超武；`index` 是 `observe.game_info` 里当前玩家 `superweapons` 的 `type`。必须先确认该类型已授予且 `charged=true`，否则拒绝；`cell` 与 `target_id` 二选一。命令入口会先右键清理残留模式/选中/放置并等待 5 帧，native 侧还会清 repair/sell/beacon/waypoint；发射后轮询 `charged` 是否变成 false；只有看到消耗才返回 `fired:true`，否则 `fired:false/outcome:"rejected"` 并说明可能被残留模式或无效目标吃掉。超时空（序号 3/4）请改用 `commands.chronosphere`；`commands.fire` 会明确拒绝。
- `commands.chronosphere(source, target) -> dict`：两段式 UI：切到 armory 页 → 点 Chronosphere cameo（`31:3`）→ 点源格 → 点目标格；源格与目标格必须不同、都在地图内。返回 `fired/outcome`，只有源超武 `charged` 被观察到消耗才 `ok`；第二段进入后失败可能已消耗充能，不能重试。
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
- `ui.sidebar_cameos(tab) -> list`：列出页签上的 cameo，格式 `"type:index"`：`type` 是 AbstractType，`index` 是该类型的 array_index；用于拼 `ui.sidebar_cameo` 的参数。中文手册把四个页签称作“建筑 / 兵营（Armory）/ 步兵 / 车辆”，这里以英文手册为准，分类仅供提示。
- `ui.sidebar_cameo(tab, item_type, item_index, right_click=False, shift=False) -> dict`：点击 cameo；`tab` 同上。
- `ui.right_click() -> dict`：右键
- `ui.superweapon_click(index, cell, target_id=None) -> dict`：超武点击
- `ui.beacon_place(cell) -> dict` / `ui.beacon_select(cell) -> dict` / `ui.beacon_delete() -> dict`：信标原语
- `ui.path_loop(cell) -> dict`：闭合路径节点
- `ui.area_guard(cell) -> dict`：Ctrl+Alt 区域守卫点击
- `ui.sequence(operations) -> dict`：一次 UI 序列

原语层不做归属、就绪、边界等业务校验；这些由 `commands.*` 负责。

## 调试路径

`game.debug` 仅在 `RA2YR_DEBUG_API=1` 时挂载，包含旧 `orders.*`、`production.*`、`buildings.*`、`beacons.*`、`superweapon.*`。这些是 proto/native 路径，不写进日常文档，也不应用于验证 UI 语义。

## 事件与时钟

- `events.subscribe(name, types=None, where=None, cooldown_frames=0, wake=True) -> dict`：`name` 是本地订阅名；`types` 过滤事件名；`where` 按事件 `data` 字段等值过滤；命中后以 `game_event` 通知送达，含 `event`、`frame`、`data`、`interrupt`、`id`。`wake=False` 只更新订阅冷却、不通知，仍可用 `events.poll` 读取。
- `events.unsubscribe(name) -> dict`：取消订阅
- `events.list() -> list`：列出当前订阅
- `events.poll(after_id=0, limit=100, types=None, where=None) -> dict`：读取该席位最近事件，返回 `events`、`latest_id`、`next_after_id`、`first_id`、`gap`、`dropped`；不会唤醒模型。每个席位独立编号，容量有界。
- `events.mute(name, on=True) -> dict`：按事件名或默认通知名静音；事件仍入账本，只是不产生通知。
- `events.list_mutes() -> list`：列出静音名。
- `clock.current_frame() -> dict`：轻量读取引擎当前帧，只读 `Unsorted::CurrentFrame`，不投影对象/地图；用于判断快照陈旧度。
- `clock.wait_frames(count, timeout=None) -> int`：等待帧推进并返回到达的帧号；超时抛异常，不发送游戏操作。长等待务必传 `timeout`，避免在帧源短暂不可用时长时间阻塞；`game_python` 本身默认 30s 超时，长轮询要显式传 `timeout_s`。

## 规则

- 脚本用 `print` 输出结果；工具结果的 `stdout` 是文本，裸表达式不会返回；
- `code` 与 `file` 二选一；`file` 是工作区相对路径；
- `helpers/` 与 `lib/` 在存在时加入 `sys.path`，可 `from your_module import ...`；
- worker 按席位常驻，命名空间跨调用保留；`reset` 重启并清空；超时/崩溃/TTL 后自动重启；
- 只读写工作区内的文件；不访问网络、子进程、系统命令或其他席位；
- 不提供原始 EnginePort、地址、proto 或 Action。
