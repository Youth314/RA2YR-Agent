"""Isolated worker process for one game_python run."""

from __future__ import annotations

import json
import os
import platform
import sys
import threading
import traceback

from pathlib import Path

#: Output frames carry at most this many characters; larger writes are split.
MAX_OUTPUT_CHARS = 64 * 1024


class SeatBusy(RuntimeError):
    """Another owner holds the seat's write lease."""

    def __init__(self, holder, since) -> None:
        self.holder = holder
        self.since = since
        super().__init__(f"seat write lease is held by {holder} since {since:.1f}")


class Exclusive:
    """``game.exclusive()`` block: hold the seat's write lease across calls."""

    def __init__(self, rpc, timeout: float = 2.0) -> None:
        self._rpc = rpc
        self._timeout = timeout
        self._held = False

    def __enter__(self):
        result = self._rpc.call("seat.acquire",
                                {"timeout": float(self._timeout)}) or {}
        if not result.get("acquired"):
            if result.get("closed"):
                raise RuntimeError(
                    f"seat write lease is closed: {result.get('reason', '')}")
            raise SeatBusy(str(result.get("holder", "?")),
                           float(result.get("since", 0.0)))
        self._held = True
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._held:
            self._held = False
            try:
                self._rpc.call("seat.release", {})
            except Exception:  # the parent may already be gone
                pass
        return False


class _Protocol:
    """Serialized worker-to-parent frames and per-run output sequencing."""

    def __init__(self, out, inp) -> None:
        self._out = out
        self._in = inp
        self._lock = threading.RLock()
        self._run_id = None
        self._seq = 0

    @property
    def input(self):
        return self._in

    def send(self, frame: dict) -> None:
        with self._lock:
            self._write(frame)

    def _write(self, frame: dict) -> None:
        self._out.write(json.dumps(frame, ensure_ascii=True) + "\n")
        self._out.flush()

    def start_run(self, run_id) -> None:
        with self._lock:
            self._run_id = run_id
            self._seq = 0

    def emit(self, run_id, stream: str, text: str) -> None:
        if not text:
            return
        with self._lock:
            if self._run_id != run_id:
                # Output from a previous run (or a leftover thread) is dropped.
                return
            for start in range(0, len(text), MAX_OUTPUT_CHARS):
                chunk = text[start:start + MAX_OUTPUT_CHARS]
                if not chunk:
                    continue
                self._seq += 1
                self._write({"type": "output", "run_id": run_id,
                             "seq": self._seq, "stream": stream,
                             "text": chunk})

    def finish_run(self, run_id, result: dict) -> None:
        # Emit the result under the same lock as output so no output frame can
        # cross it, and drop anything written after the run has ended.
        with self._lock:
            if self._run_id == run_id:
                self._run_id = None
            self._write(result)


class _Emitter:
    """Thread-safe text sink that forwards writes as output frames."""

    encoding = "utf-8"
    errors = "strict"

    def __init__(self, protocol: _Protocol, run_id, stream: str) -> None:
        self._protocol = protocol
        self._run_id = run_id
        self._stream = stream

    @property
    def closed(self) -> bool:
        return False

    def write(self, text) -> int:
        if not isinstance(text, str):
            text = str(text)
        if text:
            self._protocol.emit(self._run_id, self._stream, text)
        return len(text)

    def writelines(self, lines) -> None:
        for line in lines:
            self.write(line)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False


class RpcCallError(RuntimeError):
    """One failed worker-to-parent RPC with its submission state."""

    def __init__(self, info: dict, *, method: str, rpc_id: int) -> None:
        self.info = dict(info)
        self.error_type = str(info.get("type") or "RpcError")
        self.code = str(info.get("code") or "rpc_error")
        self.method = str(info.get("method") or method)
        self.rpc_id = info.get("rpc_id", rpc_id)
        self.phase = str(info.get("phase") or "unknown")
        self.may_have_submitted = bool(info.get("may_have_submitted", False))
        self.retryable = bool(info.get("retryable", False))
        message = str(info.get("message") or "RPC failed")
        super().__init__(
            f"{self.error_type}: {message} "
            f"[method={self.method} rpc_id={self.rpc_id} code={self.code} "
            f"phase={self.phase} "
            f"may_have_submitted={str(self.may_have_submitted).lower()} "
            f"retryable={str(self.retryable).lower()}]")


class Rpc:
    def __init__(self, protocol: _Protocol) -> None:
        self._protocol = protocol
        self._next = 0
        self._out = protocol
        self._in = protocol.input
        # The parent accepts one request/response pair at a time. Script
        # threads must not interleave their frames or read each other's reply.
        self._call_lock = threading.Lock()

    def call(self, method: str, params: dict | None = None):
        with self._call_lock:
            self._next += 1
            request_id = self._next
            request = {"type": "rpc", "id": request_id, "method": method,
                       "params": params or {}}
            self._protocol.send(request)
            line = self._in.readline()
            if not line:
                raise RuntimeError("parent closed the RPC channel")
            response = json.loads(line)
            if not response.get("ok"):
                error = response.get("error", "RPC failed")
                if isinstance(error, dict):
                    raise RpcCallError(error, method=method, rpc_id=request_id)
                raise RuntimeError(str(error))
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

    def production_status(self, type):
        return self._rpc.call("observe.production_status", {"type": type})

    def place_query(self, type, cells):
        return self._rpc.call("observe.place_query", {
            "type": type, "cells": [list(cell) for cell in cells]})

    def map_cells(self, x, y, width=1, height=1, fields=None):
        return self._rpc.call("observe.map_cells", {
            "x": x, "y": y, "width": width, "height": height,
            "fields": fields})

    def building_footprint(self, object_id):
        return self._rpc.call("observe.building_footprint",
                              {"id": int(object_id)})


class Clock:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def wait_frames(self, count: int, timeout: float | None = None):
        return self._rpc.call("clock.wait_frames",
                              {"count": count, "timeout": timeout})

    def current_frame(self):
        return self._rpc.call("clock.current_frame", {})


class Events:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def subscribe(self, name, types=None, where=None, cooldown_frames=0,
                  wake=True):
        return self._rpc.call("events.subscribe", {
            "name": name, "types": types, "where": where,
            "cooldown_frames": cooldown_frames, "wake": wake})

    def poll(self, after_id=0, limit=100, types=None, where=None):
        return self._rpc.call("events.poll", {
            "after_id": after_id, "limit": limit,
            "types": types, "where": where})

    def unsubscribe(self, name):
        return self._rpc.call("events.unsubscribe", {"name": name})

    def list(self):
        return self._rpc.call("events.list")

    def mute(self, name, on=True):
        return self._rpc.call("events.mute", {"name": name, "on": on})

    def list_mutes(self):
        return self._rpc.call("events.mutes")


class Callbacks:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def register(self, name, file, types=None, where=None,
                 cooldown_frames=0, timeout_s=30):
        return self._rpc.call("callbacks.register", {
            "name": name, "file": file, "types": types, "where": where,
            "cooldown_frames": cooldown_frames, "timeout_s": timeout_s})

    def unregister(self, name):
        return self._rpc.call("callbacks.unregister", {"name": name})

    def list(self):
        return self._rpc.call("callbacks.list")

    def last(self, name=None):
        return self._rpc.call("callbacks.last", {"name": name})


def _batch(ids, group, key="unit_ids"):
    """Explicit public IDs or one session group name; the worker resolves it."""
    if (ids is None) == (group is None):
        raise ValueError("provide exactly one of unit_ids or group")
    if group is not None:
        return {"group": str(group)}
    return {key: list(ids)}


class Commands:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def move(self, unit_ids=None, cell=None, group=None):
        return self._rpc.call("commands.move", _batch(unit_ids, group) | {
            "cell": list(cell)})

    def force_move(self, objects=None, cell=None, target_id=None, group=None):
        return self._rpc.call("commands.force_move", _batch(objects, group, "object_ids") | {
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def attack(self, objects=None, target_id=None, group=None):
        return self._rpc.call("commands.attack", _batch(objects, group, "object_ids") | {
            "target_id": target_id})

    def force_attack(self, objects=None, cell=None, target_id=None, group=None):
        return self._rpc.call("commands.force_attack", _batch(objects, group, "object_ids") | {
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def attack_move(self, unit_ids=None, cell=None, group=None):
        return self._rpc.call("commands.attack_move", _batch(unit_ids, group) | {
            "cell": list(cell)})

    def guard(self, unit_ids=None, cell=None, target_id=None, group=None):
        return self._rpc.call("commands.guard", _batch(unit_ids, group) | {
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def stop(self, objects=None, group=None):
        return self._rpc.call("commands.stop", _batch(objects, group, "object_ids"))

    def deploy(self, objects=None, group=None):
        return self._rpc.call("commands.deploy", _batch(objects, group, "object_ids"))

    def scatter(self, objects=None, group=None):
        return self._rpc.call("commands.scatter", _batch(objects, group, "object_ids"))

    def enter(self, unit_ids=None, target_id=None, group=None):
        return self._rpc.call("commands.enter", _batch(unit_ids, group) | {
            "target_id": target_id})

    def repair(self, building_ids, on=True):
        return self._rpc.call("commands.repair", {
            "building_ids": list(building_ids), "on": bool(on)})

    def sell(self, building_ids):
        return self._rpc.call("commands.sell", {"building_ids": list(building_ids)})

    def set_rally(self, building_id, cell):
        return self._rpc.call("commands.set_rally", {
            "building_id": building_id, "cell": list(cell)})

    def primary(self, building_id):
        return self._rpc.call("commands.primary", {"building_id": building_id})

    def redeploy(self, building_id, cell):
        return self._rpc.call("commands.redeploy", {
            "building_id": building_id, "cell": list(cell)})

    def produce(self, type, count=1):
        return self._rpc.call("commands.produce", {"type": type,
                                                    "count": int(count)})

    def pause(self, type):
        return self._rpc.call("commands.pause", {"type": type})

    def resume(self, type):
        return self._rpc.call("commands.resume", {"type": type})

    def cancel(self, type):
        return self._rpc.call("commands.cancel", {"type": type})

    def dequeue(self, type, count=1):
        return self._rpc.call("commands.dequeue", {"type": type,
                                                    "count": int(count)})

    def place(self, type, cell):
        return self._rpc.call("commands.place", {"type": type,
                                                  "cell": list(cell)})

    def fire(self, index, cell=None, target_id=None):
        return self._rpc.call("commands.fire", {
            "index": int(index),
            "cell": None if cell is None else list(cell),
            "target_id": target_id})

    def chronosphere(self, source, target):
        return self._rpc.call("commands.chronosphere", {
            "source": list(source), "target": list(target)})

    def beacon_place(self, cell):
        return self._rpc.call("commands.beacon_place", {"cell": list(cell)})

    def beacon_remove(self, slot=None, cell=None):
        return self._rpc.call("commands.beacon_remove", {
            "slot": slot, "cell": None if cell is None else list(cell)})

    def beacon_text(self, text, slot=None, cell=None):
        return self._rpc.call("commands.beacon_text", {
            "text": text, "slot": slot,
            "cell": None if cell is None else list(cell)})

    def path(self, unit_ids=None, points=None, loop=False, group=None):
        return self._rpc.call("commands.path", _batch(unit_ids, group) | {
            "points": list(points), "loop": bool(loop)})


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

    def click_object(self, object_id, cell):
        return self._rpc.call("ui.click_object", {
            "object_id": object_id, "cell": list(cell)})

    def set_mode(self, mode, on):
        return self._rpc.call("ui.set_mode", {"mode": mode, "on": bool(on)})

    def command(self, name, wwkey=0):
        return self._rpc.call("ui.command", {"name": name,
                                              "wwkey": int(wwkey)})

    def sidebar_tab(self, tab):
        return self._rpc.call("ui.sidebar_tab", {"tab": tab})

    def sidebar_cameos(self, tab):
        return self._rpc.call("ui.sidebar_cameos", {"tab": tab})

    def sidebar_cameo(self, tab, item_type, item_index, right_click=False,
                      shift=False):
        return self._rpc.call("ui.sidebar_cameo", {
            "tab": tab, "item_type": int(item_type),
            "item_index": int(item_index), "right_click": bool(right_click),
            "shift": bool(shift)})

    def right_click(self):
        return self._rpc.call("ui.right_click")

    def superweapon_click(self, index, cell, target_id=None):
        return self._rpc.call("ui.superweapon", {
            "index": int(index), "cell": list(cell), "target_id": target_id})

    def chronosphere(self, source, target):
        return self._rpc.call("commands.chronosphere", {
            "source": list(source), "target": list(target)})

    def beacon_place(self, cell):
        return self._rpc.call("ui.beacon_place", {"cell": list(cell)})

    def beacon_select(self, cell):
        return self._rpc.call("ui.beacon_select", {"cell": list(cell)})

    def beacon_delete(self):
        return self._rpc.call("ui.beacon_delete")

    def path_loop(self, cell):
        return self._rpc.call("ui.path_loop", {"cell": list(cell)})

    def area_guard(self, cell):
        return self._rpc.call("ui.area_guard", {"cell": list(cell)})

    def sequence(self, operations):
        return self._rpc.call("ui.sequence", {"operations": list(operations)})


class Map:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def render(self, mode="live", layers=None, bounds=None, cell_size=None,
               colors=None, items=None, name=None, background=None, rules=None):
        return self._rpc.call("map.render", {
            "mode": mode, "layers": layers, "bounds": bounds,
            "cell_size": cell_size, "colors": colors, "items": items,
            "name": name, "background": background, "rules": rules})


class Docs:
    def __init__(self, rpc: Rpc) -> None:
        self._rpc = rpc

    def list(self):
        return self._rpc.call("docs.list")

    def read(self, name):
        return self._rpc.call("docs.read", {"name": name})


class Debug:
    """Native/proto paths kept for our own troubleshooting only."""

    def __init__(self, rpc: Rpc) -> None:
        self.orders = Orders(rpc)
        self.production = Production(rpc)
        self.buildings = Buildings(rpc)
        self.beacons = Beacons(rpc)
        self.superweapon = Superweapon(rpc)


class Game:
    def __init__(self, rpc: Rpc) -> None:
        self.observe = Observe(rpc)
        self.clock = Clock(rpc)
        self.commands = Commands(rpc)
        self.events = Events(rpc)
        self.callbacks = Callbacks(rpc)
        self.groups = Groups(rpc)
        self.ui = UI(rpc)
        self.docs = Docs(rpc)
        self.map = Map(rpc)
        if os.environ.get("RA2YR_DEBUG_API") == "1":
            self.debug = Debug(rpc)
        self._rpc = rpc

    def exclusive(self, timeout: float = 2.0):
        return Exclusive(self._rpc, timeout)

    def notify(self, message, data=None, urgent=False):
        return self._rpc.call("notify", {
            "message": message, "data": {} if data is None else data,
            "urgent": urgent})

    def match_info(self):
        return self._rpc.call("match_info")

    def capabilities(self):
        return self._rpc.call("capabilities")


def _install_audit_hook(workspace: Path) -> None:
    root = str(workspace.resolve())
    # Importing a stdlib module lazily reads files outside the workspace, and
    # so does importing this package's own submodules. Those are code, not
    # seat data: keep them readable while everything else stays blocked.
    readable_roots = []
    for prefix in (sys.base_prefix, sys.prefix, sys.exec_prefix):
        try:
            value = str(Path(prefix).resolve())
        except OSError:
            continue
        if value and value not in readable_roots:
            readable_roots.append(value)
    try:
        package_root = str(Path(__file__).resolve().parent.parent)
    except OSError:
        package_root = ""
    if package_root and package_root not in readable_roots:
        readable_roots.append(package_root)

    def inside(path: str, base: str) -> bool:
        return path == base or path.startswith(base + os.sep)

    def hook(event: str, args: tuple) -> None:
        if event == "open" and args:
            path = args[0]
            if isinstance(path, (str, bytes, os.PathLike)):
                text = os.fspath(path)
                try:
                    resolved = str(Path(text).resolve())
                except OSError:
                    return
                if not (inside(resolved, root) or
                        any(inside(resolved, base) for base in readable_roots)):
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
    protocol = _Protocol(sys.__stdout__, sys.__stdin__)
    rpc = Rpc(protocol)
    game = Game(rpc)
    # Keep stdout/stderr on emitters between runs so a leftover thread writes
    # a dropped frame instead of corrupting the protocol stream.
    sys.stdout = _Emitter(protocol, None, "stdout")
    sys.stderr = _Emitter(protocol, None, "stderr")
    protocol.send({"type": "ready", "pid": os.getpid(),
                   "python": platform.python_version()})

    while True:
        line = sys.__stdin__.readline()
        if not line:
            break
        request = json.loads(line)
        if request.get("type") != "run":
            continue
        run_id = request.get("run_id")
        payload = {"type": "result", "run_id": run_id, "ok": True,
                   "exception": None}
        protocol.start_run(run_id)
        user_out = _Emitter(protocol, run_id, "stdout")
        user_err = _Emitter(protocol, run_id, "stderr")
        sys.stdout = user_out
        sys.stderr = user_err
        # A run's namespace lives only in this worker process; callbacks get
        # the triggering event and their registration name.
        namespace: dict = {"__name__": "__main__", "game": game}
        if request.get("callback") is not None:
            namespace["callback"] = request["callback"]
            namespace["event"] = request.get("event")
        try:
            source = request.get("code")
            filename = "<game_python>"
            if request.get("file"):
                filename = str(workspace / request["file"])
                source = Path(filename).read_text(encoding="utf-8")
            namespace["__file__"] = filename
            exec(compile(source or "", filename, "exec"), namespace)
        except BaseException as error:  # noqa: BLE001 - report to the model
            payload.update(ok=False, exception={
                "type": type(error).__name__,
                "message": str(error),
                "traceback": traceback.format_exc(),
            })
        user_out.flush()
        user_err.flush()
        protocol.finish_run(run_id, payload)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
