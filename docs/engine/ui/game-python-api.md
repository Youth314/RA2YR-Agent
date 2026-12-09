# game_python API

`game_python` 在隔离 worker 中执行 Python，提供只读观察、帧等待、事件、非 UI 写命令、UI 选择/点击/模式和只读文档。

## API
- `docs.list() -> list`：列出可只读查阅的文档
- `docs.read(name) -> dict`：读取一份文档的全文（只读，没有写接口）
- `events.subscribe(name, types=None, where=None, cooldown_frames=0) -> dict`：订阅游戏事件
- `events.unsubscribe(name) -> dict`：取消事件订阅
- `events.list() -> list`：列出事件订阅
- `notify(message, data=None) -> dict`：主动向模型发通知
- `commands.move(unit_ids, cell) -> dict`：移动单位
- `commands.force_move(unit_ids, cell) -> dict`：强制移动
- `commands.attack(unit_ids, target_id) -> dict`：攻击目标
- `commands.force_attack(unit_ids, cell=None, target_id=None) -> dict`：强制攻击
- `commands.attack_move(unit_ids, cell) -> dict`：攻击移动
- `commands.guard(unit_ids, cell=None, target_id=None) -> dict`：守卫区域/目标（Action 26 可观测，但合成键光标视觉待查）
- `commands.repair(building_ids) -> dict`：批量维修
- `commands.sell(building_ids) -> dict`：批量变卖
- `commands.set_rally(building_id, cell) -> dict`：设置集结点
- `commands.path(unit_ids, points, loop=False) -> dict`：路径/巡逻（实验性，纯 click 节点待复测）
- `observe.units(**filters) -> dict`：查询单位；返回 `units` 列表与 `frame`，filters 与 EnginePort.query_units 一致
- `observe.buildings(**filters) -> dict`：查询建筑；返回 `buildings` 列表与 `frame`，filters 与 EnginePort.query_buildings 一致
- `observe.game_info() -> dict`：读取对局阶段与信息
- `observe.player_state() -> dict`：读取当前玩家状态
- `clock.wait_frames(count, timeout=None) -> dict`：等待游戏帧推进，不发送游戏操作
- `observe.list_buildable(**filters) -> dict`：查询当前可建造项
- `observe.production_state() -> dict`：查询六条产线状态
- `observe.map_cells(x, y, width=1, height=1, fields=None) -> dict`：读取地图矩形
- `buildings.redeploy(building_id, x, y) -> dict`：重新部署建筑
- `buildings.unload(building_id) -> dict`：撤出驻军
- `buildings.primary(building_id) -> dict`：设主工厂
- `buildings.rally(building_id, x, y) -> dict`：设集结点
- `superweapon.launch(index, x, y) -> dict`：发射超武
- `superweapon.chronosphere(source_x, source_y, target_x, target_y) -> dict`：两段式超时空
- `orders.move(unit_ids, x, y) -> dict`：移动选中单位到地图格
- `orders.attack_move(unit_ids, x, y) -> dict`：攻击移动
- `orders.attack(unit_ids, target_id) -> dict`：攻击目标对象
- `orders.guard(unit_ids, target_id) -> dict`：守卫目标对象
- `orders.stop(unit_ids) -> dict`：停止
- `orders.deploy(unit_ids) -> dict`：部署
- `orders.scatter(unit_ids) -> dict`：散开
- `production.produce(type, count=1) -> dict`：生产单位/建筑
- `production.control(action, line) -> dict`：暂停/恢复/取消产线
- `production.place(type, x, y) -> dict`：放置已完成建筑
- `production.place_query(type, cells) -> dict`：查询放置合法性
- `groups.set(name, unit_ids) -> dict`：保存会话编组
- `groups.query() -> dict`：查询会话编组
- `groups.clear(name) -> dict`：删除会话编组
- `beacons.place(cell_x, cell_y) -> dict`：放置信标
- `beacons.remove(slot=None, cell_x=None, cell_y=None) -> dict`：删除信标
- `beacons.text(text, slot=None, cell_x=None, cell_y=None) -> dict`：设置信标文本
- `ui.select(*object_ids) -> dict`：设置精确单位选中集
- `ui.click(cell, object_id=None) -> dict`：左键点击地图格/对象
- `ui.set_mode(mode, on) -> dict`：切换维修/变卖/路径/信标模式
- `capabilities() -> list[dict]`：返回本工具暴露的方法表

## 规则

- 脚本用 `print` 输出结果；工具结果的 `stdout` 是文本，裸表达式不会返回；
- `code` 与 `file` 二选一；
- `file` 是工作区相对路径；
- worker 按席位常驻，命名空间跨调用保留；reset 重启并清空；超时/崩溃/TTL 后自动重启；
- 不提供原始 EnginePort、地址、proto 或 Action。
