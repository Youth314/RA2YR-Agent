"""Single source for the game_python worker API and generated artifacts."""

from __future__ import annotations

from dataclasses import dataclass

from typing import Any


#: UI primitives that write.  Read-only ui.* (``ui.sidebar_cameos``) stays out.
WRITE_UI: frozenset[str] = frozenset({
    "ui.select", "ui.click", "ui.click_object", "ui.set_mode", "ui.command",
    "ui.sidebar_tab", "ui.sidebar_cameo", "ui.right_click",
    "ui.superweapon", "ui.superweapon_click", "ui.beacon_place",
    "ui.beacon_select", "ui.beacon_delete", "ui.path_loop", "ui.area_guard",
    "ui.sequence",
})

#: Legacy/debug writes reachable through the same dispatcher.  They are gated
#: like commands but keep their original return structure.
_LEGACY_WRITES: frozenset[str] = frozenset({
    "orders.move", "orders.attack_move", "orders.attack", "orders.guard",
    "orders.stop", "orders.deploy", "orders.scatter",
    "production.produce", "production.control", "production.place",
    "buildings.redeploy", "buildings.unload", "buildings.primary",
    "buildings.rally",
    "superweapon.launch", "superweapon.chronosphere",
    "beacons.place", "beacons.remove", "beacons.text",
})


def gate_write(method: str) -> bool:
    """True when a call must hold its seat's write lease."""
    return (method.startswith("commands.") or method in WRITE_UI
            or method in _LEGACY_WRITES)


def receipt_write(method: str) -> bool:
    """True when the public result is the normalized write receipt."""
    return method.startswith("commands.") or method in WRITE_UI


@dataclass(frozen=True)
class Method:
    name: str
    signature: str
    summary: str


METHODS: tuple[Method, ...] = (
    Method("exclusive", "exclusive(timeout=2.0) -> context manager",
           "独占该席位的写入租约，覆盖块内多个 game.* 调用"),
    Method("docs.list", "docs.list() -> list", "列出可只读查阅的文档"),
    Method("docs.read", "docs.read(name) -> dict", "读取一份文档的全文（只读）"),
    Method("match_info", "match_info() -> dict",
           "读取本局准备信息（选项、玩家、地图摘要）；绑定席位后、进入对局前可用"),
    Method("notify", "notify(message, data=None, urgent=False) -> dict",
           "主动向模型发通知；urgent=True 请求宿主立即提醒"),
    Method("commands.move", "commands.move(unit_ids | group, cell) -> dict", "移动单位；unit_ids 与 group 二选一"),
    Method("commands.force_move", "commands.force_move(unit_ids | group, cell=None, target_id=None) -> dict", "强制移动，目标可为格或对象"),
    Method("commands.attack", "commands.attack(unit_ids | group, target_id) -> dict", "攻击目标；单位或防御建筑可用"),
    Method("commands.force_attack", "commands.force_attack(unit_ids | group, cell=None, target_id=None) -> dict", "强制攻击"),
    Method("commands.attack_move", "commands.attack_move(unit_ids | group, cell) -> dict", "攻击移动"),
    Method("commands.guard", "commands.guard(unit_ids | group, cell=None, target_id=None) -> dict", "守卫区域或目标"),
    Method("commands.stop", "commands.stop(unit_ids | group) -> dict", "S 停止并恢复自动索敌"),
    Method("commands.deploy", "commands.deploy(unit_ids | group) -> dict", "D 部署/卸载/撤驻军"),
    Method("commands.scatter", "commands.scatter(unit_ids | group) -> dict", "散开"),
    Method("commands.enter", "commands.enter(unit_ids | group, target_id) -> dict", "选中单位后点击目标，由引擎判定效果"),
    Method("commands.repair", "commands.repair(building_ids, on=True) -> dict", "设置建筑维修状态"),
    Method("commands.sell", "commands.sell(building_ids) -> dict", "批量变卖建筑"),
    Method("commands.set_rally", "commands.set_rally(building_id, cell) -> dict", "设置集结点"),
    Method("commands.primary", "commands.primary(building_id) -> dict", "设主工厂；仅生产建筑/建造厂，已主工厂不重复点击"),
    Method("commands.redeploy", "commands.redeploy(building_id, cell) -> dict", "基地车收起并移动"),
    Method("commands.produce", "commands.produce(type, count=1) -> dict", "左键点击 cameo，返回提交回执"),
    Method("commands.pause", "commands.pause(type) -> dict", "右键当前项暂停该产线；就绪建筑拒绝"),
    Method("commands.resume", "commands.resume(type) -> dict", "左键恢复暂停的产线，不加数量"),
    Method("commands.cancel", "commands.cancel(type) -> dict", "整条产线取消：就绪建筑右键取消并退款，否则先暂停再 Shift+右键"),
    Method("commands.dequeue", "commands.dequeue(type, count=1) -> dict", "暂停后右键去掉 count 个排队项，再自动恢复运行"),
    Method("commands.place", "commands.place(type, cell) -> dict", "右键清理后点 READY 并落点，由引擎最终判定"),
    Method("commands.fire", "commands.fire(index, cell=None, target_id=None) -> dict", "发射已充能单体超武，返回提交回执"),
    Method("commands.chronosphere", "commands.chronosphere(source, target) -> dict", "两段式 UI 超时空：源格+目标格，返回提交回执"),
    Method("commands.beacon_place", "commands.beacon_place(cell) -> dict", "放置信标"),
    Method("commands.beacon_remove", "commands.beacon_remove(slot=None, cell=None) -> dict", "删除信标"),
    Method("commands.beacon_text", "commands.beacon_text(text, slot=None, cell=None) -> dict", "设置信标文本（native 例外）"),
    Method("commands.path", "commands.path(unit_ids | group, points, loop=False) -> dict", "路径/巡逻，点可为格/对象/强制模式"),
    Method("observe.units", "observe.units(**filters) -> dict",
           "查询单位；返回 units 列表与 frame；filters 与 EnginePort.query_units 一致"),
    Method("observe.buildings", "observe.buildings(**filters) -> dict",
           "查询建筑；返回 buildings 列表与 frame；filters 与 EnginePort.query_buildings 一致"),
    Method("observe.game_info", "observe.game_info() -> dict", "读取对局阶段与信息"),
    Method("observe.player_state", "observe.player_state() -> dict", "读取当前玩家状态"),
    Method("clock.current_frame", "clock.current_frame() -> dict", "只读当前帧，不投影对象或地图"),
    Method("clock.wait_frames", "clock.wait_frames(count, timeout=None) -> int",
           "等待帧推进并返回到达的帧号，不发送游戏操作"),
    Method("observe.list_buildable", "observe.list_buildable(**filters) -> dict", "查询当前可建造项"),
    Method("observe.production_state", "observe.production_state() -> dict", "查询六条产线状态（按主工厂指针归线）"),
    Method("observe.production_status", "observe.production_status(type) -> dict", "按类型查询在产/排队/暂停/on_hold/就绪状态"),
    Method("observe.place_query", "observe.place_query(type, cells) -> dict", "引擎放置预检：legal 候选与逐格 proximity/can_place（锚点级）"),
    Method("observe.building_footprint", "observe.building_footprint(id) -> dict", "按引擎逐格对象表返回建筑实际占用的 cell"),
    Method("observe.map_cells", "observe.map_cells(x, y, width=1, height=1, fields=None) -> dict", "读取地图矩形"),
    Method("map.render", "map.render(mode='live', layers=None, bounds=None, cell_size=None, colors=None, items=None, name=None, background=None, rules=None) -> dict",
           "将实时或静态地图按图层/字段规则渲染为工作区 PNG；返回路径与像素信息"),
    Method("groups.set", "groups.set(name, unit_ids) -> dict", "保存会话编组"),
    Method("groups.query", "groups.query() -> dict", "查询会话编组"),
    Method("groups.clear", "groups.clear(name) -> dict", "删除会话编组"),
    Method("ui.select", "ui.select(*object_ids) -> dict", "设置精确选中集"),
    Method("ui.click", "ui.click(cell, object_id=None) -> dict", "左键点击地图格/对象"),
    Method("ui.click_object", "ui.click_object(object_id, cell) -> dict", "带显式 cell 点击对象"),
    Method("ui.set_mode", "ui.set_mode(mode, on) -> dict", "切换维修/变卖/路径/信标模式"),
    Method("ui.command", "ui.command(name, wwkey=0) -> dict", "执行 UI 命令"),
    Method("ui.sidebar_tab", "ui.sidebar_tab(tab) -> dict", "切换侧栏页签（名字或 0..3）"),
    Method("ui.sidebar_cameos", "ui.sidebar_cameos(tab, all_pages=False) -> list", "列出页签 cameo（type:index）；all_pages 列出全部条目"),
    Method("ui.sidebar_cameo", "ui.sidebar_cameo(tab, item_type, item_index, right_click=False, shift=False) -> dict", "点击 cameo；tab 可用名字或 0..3"),
    Method("ui.right_click", "ui.right_click() -> dict", "右键"),
    Method("ui.superweapon_click", "ui.superweapon_click(index, cell, target_id=None) -> dict", "超武点击"),
    Method("ui.beacon_place", "ui.beacon_place(cell) -> dict", "信标放置原语"),
    Method("ui.beacon_select", "ui.beacon_select(cell) -> dict", "信标选择原语"),
    Method("ui.beacon_delete", "ui.beacon_delete() -> dict", "信标删除原语"),
    Method("ui.path_loop", "ui.path_loop(cell) -> dict", "闭合路径节点"),
    Method("ui.area_guard", "ui.area_guard(cell) -> dict", "Ctrl+Alt 区域守卫点击"),
    Method("ui.sequence", "ui.sequence(operations) -> dict", "一次 UI 序列"),
    Method("events.subscribe", "events.subscribe(name, types=None, where=None, cooldown_frames=0, wake=True) -> dict", "订阅游戏事件"),
    Method("events.unsubscribe", "events.unsubscribe(name) -> dict", "取消事件订阅"),
    Method("events.list", "events.list() -> list", "列出事件订阅"),
    Method("events.poll", "events.poll(after_id=0, limit=100, types=None, where=None) -> dict", "按游标读取事件账本，不唤醒"),
    Method("events.mute", "events.mute(name, on=True) -> dict", "静音一个事件或通知名"),
    Method("events.list_mutes", "events.list_mutes() -> list", "列出静音名"),
    Method("callbacks.register", "callbacks.register(name, file, types=None, where=None, cooldown_frames=0, timeout_s=30) -> dict", "注册事件回调脚本；文件在工作区内"),
    Method("callbacks.unregister", "callbacks.unregister(name) -> dict", "取消事件回调"),
    Method("callbacks.list", "callbacks.list() -> list", "列出回调配置与运行状态"),
    Method("callbacks.last", "callbacks.last(name=None) -> dict", "查看回调最近一次运行"),
    Method("capabilities", "capabilities() -> list[dict]", "返回本工具暴露的方法表"),
)


def method_table() -> list[dict[str, Any]]:
    return [
        {"name": m.name, "signature": m.signature, "summary": m.summary}
        for m in METHODS
    ]


def stub_text() -> str:
    lines = ["class _Observe:", "    def units(self, **filters) -> dict: ...",
             "    def buildings(self, **filters) -> dict: ...",
             "    def game_info(self) -> dict: ...",
             "    def player_state(self) -> dict: ...",
             "    def list_buildable(self, **filters) -> dict: ...",
             "    def production_state(self) -> dict: ...",
             "    def production_status(self, type) -> dict: ...",
             "    def place_query(self, type, cells) -> dict: ...",
             "    def building_footprint(self, id) -> dict: ...",
             "    def map_cells(self, x, y, width=1, height=1, fields=None) -> dict: ...", "",
             "class _Clock:", "    def wait_frames(self, count: int, timeout: float | None = None) -> int: ...", "",
             "class _Commands:",
             "    def move(self, unit_ids, cell) -> dict: ...",
             "    def force_move(self, objects, cell=None, target_id=None) -> dict: ...",
             "    def attack(self, objects, target_id) -> dict: ...",
             "    def force_attack(self, objects, cell=None, target_id=None) -> dict: ...",
             "    def attack_move(self, unit_ids, cell) -> dict: ...",
             "    def guard(self, unit_ids, cell=None, target_id=None) -> dict: ...",
             "    def stop(self, objects) -> dict: ...",
             "    def deploy(self, objects) -> dict: ...",
             "    def scatter(self, objects) -> dict: ...",
             "    def enter(self, unit_ids, target_id) -> dict: ...",
             "    def repair(self, building_ids, on=True) -> dict: ...",
             "    def sell(self, building_ids) -> dict: ...",
             "    def set_rally(self, building_id, cell) -> dict: ...",
             "    def primary(self, building_id) -> dict: ...",
             "    def redeploy(self, building_id, cell) -> dict: ...",
             "    def redeploy(self, building_id, cell) -> dict: ...",
             "    def produce(self, type, count=1) -> dict: ...",
             "    def pause(self, type) -> dict: ...",
             "    def resume(self, type) -> dict: ...",
             "    def cancel(self, type, all=False) -> dict: ...",
             "    def place(self, type, cell) -> dict: ...",
             "    def fire(self, index, cell=None, target_id=None) -> dict: ...",
             "    def beacon_place(self, cell) -> dict: ...",
             "    def beacon_remove(self, slot=None, cell=None) -> dict: ...",
             "    def beacon_text(self, text, slot=None, cell=None) -> dict: ...",
             "    def path(self, unit_ids, points, loop=False) -> dict: ...", "",
             "class _Groups:",
             "    def set(self, name, unit_ids) -> dict: ...",
             "    def query(self) -> dict: ...",
             "    def clear(self, name) -> dict: ...", "",
             "class _UI:",
             "    def select(self, *object_ids) -> dict: ...",
             "    def click(self, cell, object_id=None) -> dict: ...",
             "    def click_object(self, object_id, cell) -> dict: ...",
             "    def set_mode(self, mode, on) -> dict: ...",
             "    def command(self, name, wwkey=0) -> dict: ...",
             "    def sidebar_tab(self, tab) -> dict: ...",
             "    def sidebar_cameos(self, tab) -> list: ...",
             "    def sidebar_cameo(self, tab, item_type, item_index, right_click=False, shift=False) -> dict: ...",
             "    def right_click(self) -> dict: ...",
             "    def superweapon_click(self, index, cell, target_id=None) -> dict: ...",
             "    def beacon_place(self, cell) -> dict: ...",
             "    def beacon_select(self, cell) -> dict: ...",
             "    def beacon_delete(self) -> dict: ...",
             "    def path_loop(self, cell) -> dict: ...",
             "    def area_guard(self, cell) -> dict: ...",
             "    def sequence(self, operations) -> dict: ...", "",
             "class _Map:",
             "    def render(self, mode='live', layers=None, bounds=None, cell_size=None, colors=None, items=None, name=None, background=None, rules=None) -> dict: ...", "",
             "class _Events:",
             "    def subscribe(self, name, types=None, where=None, cooldown_frames=0, wake=True) -> dict: ...",
             "    def unsubscribe(self, name) -> dict: ...",
             "    def list(self) -> list: ...",
    "    def poll(self, after_id=0, limit=100, types=None, where=None) -> dict: ...",
    "    def mute(self, name, on=True) -> dict: ...",
    "    def list_mutes(self) -> list: ...", "",
             "class _Callbacks:",
             "    def register(self, name, file, types=None, where=None, cooldown_frames=0, timeout_s=30) -> dict: ...",
             "    def unregister(self, name) -> dict: ...",
             "    def list(self) -> list: ...",
             "    def last(self, name=None) -> dict: ...", "",
             "class _Game:", "    observe: _Observe", "    clock: _Clock",
             "    events: _Events", "    callbacks: _Callbacks",
             "    commands: _Commands", "    groups: _Groups",
             "    ui: _UI",
             "    map: _Map",
             "    def match_info(self) -> dict: ...",
             "    def notify(self, message, data=None, urgent=False) -> dict: ...",
             "    def capabilities(self) -> list[dict]: ...", "",
             "game: _Game"]
    return "\n".join(lines) + "\n"


def docs_text() -> str:
    lines = ["# game_python API", "",
             "`game_python` 在隔离 worker 中执行 Python：只读观察、UI 语义命令、UI 原语和帧等待。", "",
             "## API"]
    lines += [f"- `{m.signature}`：{m.summary}" for m in METHODS]
    lines += ["", "## 规则", "",
              "- `code` 与 `file` 二选一；",
              "- `file` 是工作区相对路径；",
              "- 每个 run 使用独立 worker，命名空间只在本次运行内有效；",
              "- 同一席位可并行运行多个脚本（model 上限 4，回调上限 2）；写操作由席位写入租约串行；",
              "- 事件回调脚本注册时提供 `name` 与 `file`，运行时全局变量 `event` 是触发事件、`callback` 是名称；",
              "- 不提供原始 EnginePort、地址、proto 或 Action。"]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        print("game_python spec: ok")
        return 0
    print(docs_text(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
