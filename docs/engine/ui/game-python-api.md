# game_python API

`game_python` 在按席位常驻的隔离 worker 中执行 Python：只读观察、帧等待、事件、语义命令、UI 选择/点击/模式和只读文档。worker 内可直接访问全局 `game`。

## 调用约定

- 坐标一律是地图格 `[x, y]`，不是引擎坐标；`cell` 参数接受二元组或列表。
- `unit_ids`、`building_ids`、`target_id` 使用 `observe.*` 返回的观测 `id`；不要自行构造，也不要跨服务实例或跨对局沿用。
- `commands.*` 与 `ui.*` 返回回执，只表示已派发，效果需要再观测。`commands.*` 回执含 `submitted`、`outcome`、`failed_step`、`completed_steps`、`error`、`as_of_frame`、`generation`、`last_action`；`ui.*` 回执含 `submitted`、`as_of_frame`、`generation`。
- 其余方法返回与同名 MCP 工具一致的结构；`clock.wait_frames` 返回到达的帧号（整数）。
- `commands.*` 在内部设置选中集，不依赖调用前选了什么；`commands.repair/sell` 会切换显示模式，结束后清空选中集。
- `commands.*` 是 UI 决策入口，新逻辑优先用它；`orders.*` 是迁移中的旧路径，只用于对照。

## API

### 文档与能力

- `docs.list() -> list`：列出可只读查阅的文档
- `docs.read(name) -> dict`：读取一份文档的全文（只读，没有写接口）
- `capabilities() -> list[dict]`：返回本工具暴露的方法表
- `notify(message, data=None) -> dict`：主动向模型发通知

### 观察

- `observe.units(**filters) -> dict`：查询已观测单位；返回 `units` 与 `frame`。filters：`id`、`type_name`、`owner`（`self`，或玩家编号及其纯数字字符串）、`visible`、`fields`；取交集。
- `observe.buildings(**filters) -> dict`：查询已观测建筑；返回 `buildings` 与 `frame`。filters 同 `observe.units`。
- `observe.game_info() -> dict`：对局阶段（`stage=2` 表示 `in_game`）、帧号、玩家名单、国家、败北状态与 `superweapons` 序号表。
- `observe.player_state() -> dict`：当前玩家的身份、资金、电力与信标（`slot` 用于删除或改字）。
- `observe.production_state() -> dict`：按侧边栏顺序返回六条产线；`current` 是在产物品，`queue` 是后续队列，`ready_to_place` 表示建筑已完工等待放置。
- `observe.list_buildable(**filters) -> dict`：可建造类型及可用状态；filters：`include_unavailable`、`kind`、`line`。
- `observe.map_cells(x, y, width=1, height=1, fields=None) -> dict`：读取矩形地图区域，一次最多 1024 格；`fields` 省略时返回 `land_type`、`shrouded`、`visible`。

`fields` 省略时返回精简字段，`fields=["*"]` 返回全部字段且不能与其他字段混用；显式指定字段时自动补上 `id`、`visible`、`observed_frame`。不可见记录只是最后可见状态，不代表对象仍存在。

### 命令（UI 路径）

- `commands.move(unit_ids, cell) -> dict`：移动到地图格
- `commands.force_move(unit_ids, cell) -> dict`：强制移动（Alt）
- `commands.attack(unit_ids, target_id) -> dict`：攻击目标对象
- `commands.force_attack(unit_ids, cell=None, target_id=None) -> dict`：强制攻击（Ctrl）；`cell` 与 `target_id` 二选一
- `commands.attack_move(unit_ids, cell) -> dict`：攻击移动（Ctrl+Shift）
- `commands.guard(unit_ids, cell=None, target_id=None) -> dict`：守卫区域（`cell`）或目标（`target_id`）
- `commands.repair(building_ids) -> dict`：批量维修建筑（进入维修模式逐座点击）
- `commands.sell(building_ids) -> dict`：批量变卖建筑（进入变卖模式逐座点击）
- `commands.set_rally(building_id, cell) -> dict`：设置建筑集结点
- `commands.path(unit_ids, points, loop=False) -> dict`：路径/巡逻（实验性）；`points` 至少两个，`loop` 至少三个

### 旧路径

`orders.*` 保留用于旧 Action 对照，返回旧 EnginePort 结构：

- `orders.move(unit_ids, x, y) -> dict`
- `orders.attack_move(unit_ids, x, y) -> dict`
- `orders.attack(unit_ids, target_id) -> dict`
- `orders.guard(unit_ids, target_id) -> dict`
- `orders.stop(unit_ids) -> dict`
- `orders.deploy(unit_ids) -> dict`
- `orders.scatter(unit_ids) -> dict`

### 生产与建造

- `production.produce(type, count=1) -> dict`：提交生产；建筑一次一座，返回 `confirmed`
- `production.control(action, line) -> dict`：`action` 为 `suspend` / `resume` / `cancel_current`；`line` 为 `structures` / `defense` / `infantry` / `vehicles` / `naval` / `aircraft`
- `production.place(type, x, y) -> dict`：放置已完工建筑，返回逐格放置原因
- `production.place_query(type, cells) -> dict`：只读查询放置合法性，最多 1024 格

`type` 取自 `observe.list_buildable` 或 `observe.production_state`；按返回的类型标识或名称填写。

### 建筑、编组、信标、超武

- `buildings.redeploy(building_id, x, y) -> dict`：回收为基地车
- `buildings.unload(building_id) -> dict`：撤出驻军
- `buildings.primary(building_id) -> dict`：设主工厂；已是主工厂时 `changed=false` 且不发送事件，不会取消
- `buildings.rally(building_id, x, y) -> dict`：设集结点（与 `commands.set_rally` 等价）
- `groups.set(name, unit_ids) -> dict` / `groups.query() -> dict` / `groups.clear(name) -> dict`：保存、查询、删除会话编组
- `beacons.place(cell_x, cell_y) -> dict`：放置信标
- `beacons.remove(slot=None, cell_x=None, cell_y=None) -> dict`：删除信标
- `beacons.text(text, slot=None, cell_x=None, cell_y=None) -> dict`：设置信标文本
- `superweapon.launch(index, x, y) -> dict`：发射超武；`index` 来自 `observe.game_info` 当前玩家的 `superweapons` 序号，序号 3、4 改用 `superweapon.chronosphere`
- `superweapon.chronosphere(source_x, source_y, target_x, target_y) -> dict`：两段式超时空

### UI 原语

- `ui.select(*object_ids) -> dict`：设置精确选中集
- `ui.click(cell, object_id=None) -> dict`：左键点击地图格；给 `object_id` 时点击该对象
- `ui.set_mode(mode, on) -> dict`：切换显示模式，`mode` 为 `repair` / `sell` / `waypoint` / `beacon`

### 事件与时钟

- `events.subscribe(name, types=None, where=None, cooldown_frames=0) -> dict`：`name` 是本地订阅名；`types` 过滤事件名；`where` 按事件 `data` 字段等值过滤；命中后以 `game_event` 通知送达，含 `event`、`frame`、`data`、`interrupt`
- `events.unsubscribe(name) -> dict`：取消订阅
- `events.list() -> list`：列出当前订阅
- `clock.wait_frames(count, timeout=None) -> int`：等待帧推进并返回到达的帧号；超时抛异常，不发送游戏操作

## 规则

- 脚本用 `print` 输出结果；工具结果的 `stdout` 是文本，裸表达式不会返回；
- `code` 与 `file` 二选一；`file` 是工作区相对路径；
- `helpers/` 与 `lib/` 在存在时加入 `sys.path`，可 `from your_module import ...`；
- worker 按席位常驻，命名空间跨调用保留；`reset` 重启并清空；超时/崩溃/TTL 后自动重启；
- 只读写工作区内的文件；不访问网络、子进程、系统命令或其他席位；
- 不提供原始 EnginePort、地址、proto 或 Action。
