"""Isolated worker for one game_python call (P1, per-call process)."""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import sys
import traceback

from pathlib import Path


class Rpc:
    def __init__(self) -> None:
        self._next = 0
        self._out = sys.__stdout__
        self._in = sys.__stdin__

    def call(self, method: str, params: dict | None = None):
        self._next += 1
        request = {"type": "rpc", "id": self._next, "method": method,
                   "params": params or {}}
        self._out.write(json.dumps(request) + "\n")
        self._out.flush()
        line = self._in.readline()
        if not line:
            raise RuntimeError("parent closed the RPC channel")
        response = json.loads(line)
        if not response.get("ok"):
            raise RuntimeError(response.get("error", "RPC failed"))
        return response.get("result")


class Observe:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def units(self, **filters):
        return self._rpc.call("observe.units", filters)

    def buildings(self, **filters):
        return self._rpc.call("observe.buildings", filters)

    def game_info(self):
        return self._rpc.call("observe.game_info")

    def player_state(self):
        return self._rpc.call("observe.player_state")

    def list_buildable(self, **filters):
        return self._rpc.call("observe.list_buildable", filters)

    def production_state(self):
        return self._rpc.call("observe.production_state")

    def map_cells(self, x, y, width=1, height=1, fields=None):
        return self._rpc.call("observe.map_cells", {
            "x": x, "y": y, "width": width, "height": height,
            "fields": fields})


class Clock:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def wait_frames(self, count: int, timeout: float | None = None):
        return self._rpc.call("clock.wait_frames",
                              {"count": count, "timeout": timeout})


class Events:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def subscribe(self, name, types=None, where=None, cooldown_frames=0):
        return self._rpc.call("events.subscribe", {
            "name": name, "types": types, "where": where,
            "cooldown_frames": cooldown_frames})

    def unsubscribe(self, name):
        return self._rpc.call("events.unsubscribe", {"name": name})

    def list(self):
        return self._rpc.call("events.list")


class Commands:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def move(self, unit_ids, cell):
        return self._rpc.call("commands.move", {"unit_ids": list(unit_ids),
                                                 "cell": list(cell)})

    def force_move(self, unit_ids, cell):
        return self._rpc.call("commands.force_move", {"unit_ids": list(unit_ids),
                                                       "cell": list(cell)})

    def attack(self, unit_ids, target_id):
        return self._rpc.call("commands.attack", {"unit_ids": list(unit_ids),
                                                   "target_id": target_id})

    def force_attack(self, unit_ids, cell=None, target_id=None):
        return self._rpc.call("commands.force_attack", {
            "unit_ids": list(unit_ids),
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def attack_move(self, unit_ids, cell):
        return self._rpc.call("commands.attack_move", {
            "unit_ids": list(unit_ids), "cell": list(cell)})

    def guard(self, unit_ids, cell=None, target_id=None):
        return self._rpc.call("commands.guard", {
            "unit_ids": list(unit_ids),
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def repair(self, building_ids):
        return self._rpc.call("commands.repair", {"building_ids": list(building_ids)})

    def sell(self, building_ids):
        return self._rpc.call("commands.sell", {"building_ids": list(building_ids)})

    def set_rally(self, building_id, cell):
        return self._rpc.call("commands.set_rally", {
            "building_id": building_id, "cell": list(cell)})

    def path(self, unit_ids, points, loop=False):
        return self._rpc.call("commands.path", {
            "unit_ids": list(unit_ids), "points": [list(p) for p in points],
            "loop": bool(loop)})


class Orders:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def move(self, unit_ids, x, y):
        return self._rpc.call("orders.move", {"unit_ids": list(unit_ids),
                                               "x": x, "y": y})

    def attack_move(self, unit_ids, x, y):
        return self._rpc.call("orders.attack_move", {"unit_ids": list(unit_ids),
                                                      "x": x, "y": y})

    def attack(self, unit_ids, target_id):
        return self._rpc.call("orders.attack", {"unit_ids": list(unit_ids),
                                                 "target_id": target_id})

    def guard(self, unit_ids, target_id):
        return self._rpc.call("orders.guard", {"unit_ids": list(unit_ids),
                                                "target_id": target_id})

    def stop(self, unit_ids):
        return self._rpc.call("orders.stop", {"unit_ids": list(unit_ids)})

    def deploy(self, unit_ids):
        return self._rpc.call("orders.deploy", {"unit_ids": list(unit_ids)})

    def scatter(self, unit_ids):
        return self._rpc.call("orders.scatter", {"unit_ids": list(unit_ids)})


class Production:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def produce(self, type, count=1):
        return self._rpc.call("production.produce", {"type": type, "count": count})

    def control(self, action, line):
        return self._rpc.call("production.control", {"action": action, "line": line})

    def place(self, type, x, y):
        return self._rpc.call("production.place", {"type": type, "x": x, "y": y})

    def place_query(self, type, cells):
        return self._rpc.call("production.place_query",
                              {"type": type, "cells": cells})


class Groups:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def set(self, name, unit_ids):
        return self._rpc.call("groups.set", {"name": name,
                                              "unit_ids": list(unit_ids)})

    def query(self):
        return self._rpc.call("groups.query")

    def clear(self, name):
        return self._rpc.call("groups.clear", {"name": name})


class Beacons:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def place(self, cell_x, cell_y):
        return self._rpc.call("beacons.place", {"cell_x": cell_x, "cell_y": cell_y})

    def remove(self, slot=None, cell_x=None, cell_y=None):
        return self._rpc.call("beacons.remove", {"slot": slot, "cell_x": cell_x,
                                                  "cell_y": cell_y})

    def text(self, text, slot=None, cell_x=None, cell_y=None):
        return self._rpc.call("beacons.text", {"text": text, "slot": slot,
                                                "cell_x": cell_x, "cell_y": cell_y})


class Buildings:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def redeploy(self, building_id, x, y):
        return self._rpc.call("buildings.redeploy", {"building_id": building_id,
                                                      "x": x, "y": y})

    def unload(self, building_id):
        return self._rpc.call("buildings.unload", {"building_id": building_id})

    def primary(self, building_id):
        return self._rpc.call("buildings.primary", {"building_id": building_id})

    def rally(self, building_id, x, y):
        return self._rpc.call("buildings.rally", {"building_id": building_id,
                                                   "x": x, "y": y})


class Superweapon:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def launch(self, index, x, y):
        return self._rpc.call("superweapon.launch", {"index": index, "x": x, "y": y})

    def chronosphere(self, source_x, source_y, target_x, target_y):
        return self._rpc.call("superweapon.chronosphere", {
            "source_x": source_x, "source_y": source_y,
            "target_x": target_x, "target_y": target_y})


class UI:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def select(self, *object_ids):
        return self._rpc.call("ui.select", {"object_ids": list(object_ids)})

    def click(self, cell, object_id=None):
        return self._rpc.call("ui.click", {"cell": list(cell),
                                            "object_id": object_id})

    def set_mode(self, mode, on):
        return self._rpc.call("ui.set_mode", {"mode": mode, "on": bool(on)})


class Docs:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def list(self):
        return self._rpc.call("docs.list")

    def read(self, name):
        return self._rpc.call("docs.read", {"name": name})


class Game:
    def __init__(self, rpc: Rpc) -> None:
        self.observe = Observe(rpc)
        self.clock = Clock(rpc)
        self.commands = Commands(rpc)
        self.events = Events(rpc)
        self.orders = Orders(rpc)
        self.production = Production(rpc)
        self.groups = Groups(rpc)
        self.beacons = Beacons(rpc)
        self.buildings = Buildings(rpc)
        self.superweapon = Superweapon(rpc)
        self.ui = UI(rpc)
        self.docs = Docs(rpc)
        self._rpc = rpc

    def notify(self, message, data=None):
        return self._rpc.call("notify", {"message": message,
                                          "data": {} if data is None else data})

    def capabilities(self):
        return self._rpc.call("capabilities")


def _install_audit_hook(workspace: Path) -> None:
    root = str(workspace.resolve())

    def hook(event: str, args: tuple) -> None:
        if event == "open" and args:
            path = args[0]
            if isinstance(path, (str, bytes, os.PathLike)):
                text = os.fspath(path)
                try:
                    resolved = str(Path(text).resolve())
                except OSError:
                    return
                if not (resolved == root or resolved.startswith(root + os.sep)):
                    raise PermissionError("file access is limited to the workspace")
        elif event in {"os.system", "subprocess.Popen", "socket.__new__",
                       "ctypes.dlopen", "ctypes.dlsym"}:
            raise PermissionError(f"blocked operation: {event}")

    sys.addaudithook(hook)


def main() -> int:
    init = json.loads(sys.__stdin__.readline() or "{}")
    workspace = Path(init["workspace"]).resolve()
    # `lib` is the application-owned scratch layout; `helpers` is the agent's
    # own workspace convention. Both are importable when they exist.
    for name in ("lib", "helpers"):
        path = workspace / name
        if path.is_dir():
            sys.path.insert(0, str(path))
    _install_audit_hook(workspace)
    rpc = Rpc()
    game = Game(rpc)
    namespace: dict = {"__name__": "__main__", "game": game}

    while True:
        line = sys.__stdin__.readline()
        if not line:
            break
        request = json.loads(line)
        if request.get("type") != "run":
            continue
        run_id = request.get("run_id")
        user_out, user_err = io.StringIO(), io.StringIO()
        payload = {"type": "result", "run_id": run_id, "ok": True,
                   "stdout": "", "stderr": "", "exception": None}
        try:
            source = request.get("code")
            filename = "<game_python>"
            if request.get("file"):
                filename = str(workspace / request["file"])
                source = Path(filename).read_text(encoding="utf-8")
            namespace["__file__"] = filename
            with contextlib.redirect_stdout(user_out), \
                    contextlib.redirect_stderr(user_err):
                exec(compile(source or "", filename, "exec"), namespace)
        except BaseException as error:  # noqa: BLE001 - report to the model
            payload.update(ok=False, exception={
                "type": type(error).__name__,
                "message": str(error),
                "traceback": traceback.format_exc(),
            })
        payload["stdout"] = user_out.getvalue()
        payload["stderr"] = user_err.getvalue()
        sys.__stdout__.write(json.dumps(payload) + "\n")
        sys.__stdout__.flush()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
