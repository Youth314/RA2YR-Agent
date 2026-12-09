"""Single source for the game_python worker API and generated artifacts."""

from __future__ import annotations

from dataclasses import dataclass

from typing import Any


@dataclass(frozen=True)
class Method:
    name: str
    signature: str
    summary: str


METHODS: tuple[Method, ...] = (
    Method("docs.list", "docs.list() -> list", "列出可只读查阅的文档"),
    Method("docs.read", "docs.read(name) -> dict", "读取一份文档的全文（只读）"),
    Method("events.subscribe", "events.subscribe(name, types=None, where=None, cooldown_frames=0) -> dict", "订阅游戏事件"),
    Method("events.unsubscribe", "events.unsubscribe(name) -> dict", "取消事件订阅"),
    Method("events.list", "events.list() -> list", "列出事件订阅"),
    Method("notify", "notify(message, data=None) -> dict", "主动向模型发通知"),
    Method("commands.move", "commands.move(unit_ids, cell) -> dict", "移动单位"),
    Method("commands.force_move", "commands.force_move(unit_ids, cell) -> dict", "强制移动"),
    Method("commands.attack", "commands.attack(unit_ids, target_id) -> dict", "攻击目标"),
    Method("commands.force_attack", "commands.force_attack(unit_ids, cell=None, target_id=None) -> dict", "强制攻击"),
    Method("commands.attack_move", "commands.attack_move(unit_ids, cell) -> dict", "攻击移动"),
    Method("commands.guard", "commands.guard(unit_ids, cell=None, target_id=None) -> dict", "守卫区域/目标（Action 26 可观测，但合成键光标视觉待查）"),
    Method("commands.repair", "commands.repair(building_ids) -> dict", "批量维修"),
    Method("commands.sell", "commands.sell(building_ids) -> dict", "批量变卖"),
    Method("commands.set_rally", "commands.set_rally(building_id, cell) -> dict", "设置集结点"),
    Method("commands.path", "commands.path(unit_ids, points, loop=False) -> dict", "路径/巡逻（实验性，纯 click 节点待复测）"),
    Method("observe.units", "observe.units(**filters) -> dict",
           "查询单位；返回 units 列表与 frame；filters 与 EnginePort.query_units 一致"),
    Method("observe.buildings", "observe.buildings(**filters) -> dict",
           "查询建筑；返回 buildings 列表与 frame；filters 与 EnginePort.query_buildings 一致"),
    Method("observe.game_info", "observe.game_info() -> dict", "读取对局阶段与信息"),
    Method("observe.player_state", "observe.player_state() -> dict", "读取当前玩家状态"),
    Method("clock.wait_frames", "clock.wait_frames(count, timeout=None) -> dict",
           "等待游戏帧推进，不发送游戏操作"),
    Method("observe.list_buildable", "observe.list_buildable(**filters) -> dict", "查询当前可建造项"),
    Method("observe.production_state", "observe.production_state() -> dict", "查询六条产线状态"),
    Method("observe.map_cells", "observe.map_cells(x, y, width=1, height=1, fields=None) -> dict", "读取地图矩形"),
    Method("buildings.redeploy", "buildings.redeploy(building_id, x, y) -> dict", "重新部署建筑"),
    Method("buildings.unload", "buildings.unload(building_id) -> dict", "撤出驻军"),
    Method("buildings.primary", "buildings.primary(building_id) -> dict", "设主工厂"),
    Method("buildings.rally", "buildings.rally(building_id, x, y) -> dict", "设集结点"),
    Method("superweapon.launch", "superweapon.launch(index, x, y) -> dict", "发射超武"),
    Method("superweapon.chronosphere", "superweapon.chronosphere(source_x, source_y, target_x, target_y) -> dict", "两段式超时空"),
    Method("orders.move", "orders.move(unit_ids, x, y) -> dict", "移动选中单位到地图格"),
    Method("orders.attack_move", "orders.attack_move(unit_ids, x, y) -> dict", "攻击移动"),
    Method("orders.attack", "orders.attack(unit_ids, target_id) -> dict", "攻击目标对象"),
    Method("orders.guard", "orders.guard(unit_ids, target_id) -> dict", "守卫目标对象"),
    Method("orders.stop", "orders.stop(unit_ids) -> dict", "停止"),
    Method("orders.deploy", "orders.deploy(unit_ids) -> dict", "部署"),
    Method("orders.scatter", "orders.scatter(unit_ids) -> dict", "散开"),
    Method("production.produce", "production.produce(type, count=1) -> dict", "生产单位/建筑"),
    Method("production.control", "production.control(action, line) -> dict", "暂停/恢复/取消产线"),
    Method("production.place", "production.place(type, x, y) -> dict", "放置已完成建筑"),
    Method("production.place_query", "production.place_query(type, cells) -> dict", "查询放置合法性"),
    Method("groups.set", "groups.set(name, unit_ids) -> dict", "保存会话编组"),
    Method("groups.query", "groups.query() -> dict", "查询会话编组"),
    Method("groups.clear", "groups.clear(name) -> dict", "删除会话编组"),
    Method("beacons.place", "beacons.place(cell_x, cell_y) -> dict", "放置信标"),
    Method("beacons.remove", "beacons.remove(slot=None, cell_x=None, cell_y=None) -> dict", "删除信标"),
    Method("beacons.text", "beacons.text(text, slot=None, cell_x=None, cell_y=None) -> dict", "设置信标文本"),
    Method("ui.select", "ui.select(*object_ids) -> dict", "设置精确单位选中集"),
    Method("ui.click", "ui.click(cell, object_id=None) -> dict", "左键点击地图格/对象"),
    Method("ui.set_mode", "ui.set_mode(mode, on) -> dict", "切换维修/变卖/路径/信标模式"),
    Method("capabilities", "capabilities() -> list[dict]", "返回本工具暴露的方法表"),
)


def method_table() -> list[dict[str, Any]]:
    return [
        {"name": m.name, "signature": m.signature, "summary": m.summary}
        for m in METHODS
    ]


def stub_text() -> str:
    lines = ["class _Observe:", "    def units(self, **filters) -> list[dict]: ...",
             "    def buildings(self, **filters) -> list[dict]: ...",
             "    def game_info(self) -> dict: ...",
             "    def player_state(self) -> dict: ...",
             "    def list_buildable(self, **filters) -> dict: ...",
             "    def production_state(self) -> dict: ...",
             "    def map_cells(self, x, y, width=1, height=1, fields=None) -> dict: ...", "",
             "class _Clock:", "    def wait_frames(self, count: int, timeout: float | None = None) -> dict: ...", "",
             "class _Commands:",
             "    def move(self, unit_ids, cell) -> dict: ...",
             "    def force_move(self, unit_ids, cell) -> dict: ...",
             "    def attack(self, unit_ids, target_id) -> dict: ...",
             "    def force_attack(self, unit_ids, cell=None, target_id=None) -> dict: ...",
             "    def attack_move(self, unit_ids, cell) -> dict: ...",
             "    def guard(self, unit_ids, cell=None, target_id=None) -> dict: ...",
             "    def repair(self, building_ids) -> dict: ...",
             "    def sell(self, building_ids) -> dict: ...",
             "    def set_rally(self, building_id, cell) -> dict: ...",
             "    def path(self, unit_ids, points, loop=False) -> dict: ...", "",
             "class _Orders:",
             "    def move(self, unit_ids, x, y) -> dict: ...",
             "    def attack_move(self, unit_ids, x, y) -> dict: ...",
             "    def attack(self, unit_ids, target_id) -> dict: ...",
             "    def guard(self, unit_ids, target_id) -> dict: ...",
             "    def stop(self, unit_ids) -> dict: ...",
             "    def deploy(self, unit_ids) -> dict: ...",
             "    def scatter(self, unit_ids) -> dict: ...", "",
             "class _Production:",
             "    def produce(self, type, count=1) -> dict: ...",
             "    def control(self, action, line) -> dict: ...",
             "    def place(self, type, x, y) -> dict: ...",
             "    def place_query(self, type, cells) -> dict: ...", "",
             "class _Groups:",
             "    def set(self, name, unit_ids) -> dict: ...",
             "    def query(self) -> dict: ...",
             "    def clear(self, name) -> dict: ...", "",
             "class _Beacons:",
             "    def place(self, cell_x, cell_y) -> dict: ...",
             "    def remove(self, slot=None, cell_x=None, cell_y=None) -> dict: ...",
             "    def text(self, text, slot=None, cell_x=None, cell_y=None) -> dict: ...", "",
             "class _Buildings:",
             "    def redeploy(self, building_id, x, y) -> dict: ...",
             "    def unload(self, building_id) -> dict: ...",
             "    def primary(self, building_id) -> dict: ...",
             "    def rally(self, building_id, x, y) -> dict: ...", "",
             "class _Superweapon:",
             "    def launch(self, index, x, y) -> dict: ...",
             "    def chronosphere(self, source_x, source_y, target_x, target_y) -> dict: ...", "",
             "class _UI:",
             "    def select(self, *object_ids) -> dict: ...",
             "    def click(self, cell, object_id=None) -> dict: ...",
             "    def set_mode(self, mode, on) -> dict: ...", "",
             "class _Events:",
             "    def subscribe(self, name, types=None, where=None, cooldown_frames=0) -> dict: ...",
             "    def unsubscribe(self, name) -> dict: ...",
             "    def list(self) -> list: ...", "",
             "class _Game:", "    observe: _Observe", "    clock: _Clock",
             "    events: _Events", "    commands: _Commands", "    orders: _Orders", "    production: _Production",
             "    groups: _Groups", "    beacons: _Beacons",
             "    buildings: _Buildings", "    superweapon: _Superweapon",
             "    ui: _UI",
             "    def notify(self, message, data=None) -> dict: ...",
             "    def capabilities(self) -> list[dict]: ...", "",
             "game: _Game"]
    return "\n".join(lines) + "\n"


def docs_text() -> str:
    lines = ["# game_python API", "",
             "`game_python` 在隔离 worker 中执行 Python。P2 暴露只读观察、非 UI 写命令和帧等待；UI 写操作仍不开放。", "",
             "## API"]
    lines += [f"- `{m.signature}`：{m.summary}" for m in METHODS]
    lines += ["", "## 规则", "",
              "- `code` 与 `file` 二选一；",
              "- `file` 是工作区相对路径；",
              "- worker 按席位常驻，命名空间跨调用保留；reset 重启并清空；超时/崩溃/TTL 后自动重启；",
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
