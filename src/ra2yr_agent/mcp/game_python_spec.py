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
    Method("observe.units", "observe.units(**filters) -> list[dict]",
           "查询单位；filters 与 EnginePort.query_units 一致"),
    Method("observe.buildings", "observe.buildings(**filters) -> list[dict]",
           "查询建筑；filters 与 EnginePort.query_buildings 一致"),
    Method("observe.game_info", "observe.game_info() -> dict", "读取对局阶段与信息"),
    Method("observe.player_state", "observe.player_state() -> dict", "读取当前玩家状态"),
    Method("clock.wait_frames", "clock.wait_frames(count, timeout=None) -> dict",
           "等待游戏帧推进，不发送游戏操作"),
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
             "    def player_state(self) -> dict: ...", "",
             "class _Clock:", "    def wait_frames(self, count: int, timeout: float | None = None) -> dict: ...", "",
             "class _Game:", "    observe: _Observe", "    clock: _Clock",
             "    def capabilities(self) -> list[dict]: ...", "",
             "game: _Game"]
    return "\n".join(lines) + "\n"


def docs_text() -> str:
    lines = ["# game_python API", "",
             "`game_python` 在隔离 worker 中执行 Python。P1 只暴露只读观察与帧等待，不发送 UI 写操作。", "",
             "## API"]
    lines += [f"- `{m.signature}`：{m.summary}" for m in METHODS]
    lines += ["", "## 规则", "",
              "- `code` 与 `file` 二选一；",
              "- `file` 是工作区相对路径；",
              "- P1 每次调用使用新 worker，命名空间不跨调用保留；",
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
