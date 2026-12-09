"""Parent-side runner for the isolated game_python worker (P1)."""

from __future__ import annotations

import dataclasses
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Mapping

from ra2yr_agent.game_api import GameAPI
from ra2yr_agent.game_commands import GameCommands
from ra2yr_agent.paths import REPO_ROOT

from .game_python_spec import method_table

MAX_TIMEOUT = 120.0

#: Agent-facing documents served read-only; paths stay inside the checkout.
DOCS = {
    "game-python-api": ("game_python API", REPO_ROOT / "docs/engine/ui/game-python-api.md"),
}


class GamePythonError(RuntimeError):
    pass


class _ObjectCells:
    def __init__(self, port) -> None:
        self._port = port

    def refresh(self) -> None:
        self._port.refresh_state(force=True)
        self._port._require_in_game()

    def validate(self, object_id: int, *, kind: str | None = None,
                 owned: bool = False) -> None:
        self._port._pool.resolve_address(object_id, kind=kind, owned=owned)

    def cell_of(self, object_id: int):
        pool = self._port._pool
        kind = pool.kind_of(object_id)
        if kind not in {"units", "buildings"}:
            raise GamePythonError(f"object {object_id} is not currently observed")
        for row in pool.rows(kind, visible=True):
            if row.get("id") == object_id:
                position = row.get("position") or {}
                return (int(position["cell_x"]), int(position["cell_y"]))
        raise GamePythonError(f"object {object_id} has no visible cell")


class GamePythonRunner:
    """Persistent worker for one seat; one run at a time.

    The worker process may serve many calls. Files are the durable layer; the
    namespace survives until a reset, timeout, crash, TTL expiry, or close.
    """

    def __init__(self, port: Any, workspace: Path, *,
                 idle_ttl_s: float = 600.0, events: Any | None = None,
                 client: str | None = None, prepare_layout: bool = True) -> None:
        self._port = port
        self._events = events
        self._client = client or "<anonymous>"
        self._workspace = Path(workspace)
        # A caller-owned workspace (the session directory) already has its own
        # layout; only the application-owned scratch directory is created here.
        self._prepare_layout = bool(prepare_layout)
        self._idle_ttl_s = float(idle_ttl_s)
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue[str | None] | None = None
        self._last_used = 0.0
        self._next_run = 0
        self._dead = False
        self._commands: GameCommands | None = None
        self._api: GameAPI | None = None

    @staticmethod
    def _result(value):
        return dataclasses.asdict(value) if dataclasses.is_dataclass(value) else value

    def _api_layer(self) -> GameAPI:
        if self._api is None:
            self._api = GameAPI(self._port._game_commands(), self._port._pool)
        return self._api

    def _command_layer(self) -> GameCommands:
        if self._commands is None:
            self._commands = GameCommands(self._api_layer(),
                                          _ObjectCells(self._port))
        return self._commands

    def _rpc(self, method: str, params: Mapping[str, Any]) -> Any:
        if method == "commands.move":
            return self._result(self._command_layer().move(
                params["unit_ids"], tuple(params["cell"])))
        if method == "commands.force_move":
            return self._result(self._command_layer().force_move(
                params["unit_ids"], tuple(params["cell"])))
        if method == "commands.attack":
            return self._result(self._command_layer().attack(
                params["unit_ids"], int(params["target_id"])))
        if method == "commands.force_attack":
            return self._result(self._command_layer().force_attack(
                params["unit_ids"],
                cell=(tuple(params["cell"]) if params.get("cell") else None),
                target_id=params.get("target_id")))
        if method == "commands.attack_move":
            return self._result(self._command_layer().attack_move(
                params["unit_ids"], tuple(params["cell"])))
        if method == "commands.guard":
            return self._result(self._command_layer().guard(
                params["unit_ids"],
                cell=(tuple(params["cell"]) if params.get("cell") else None),
                target_id=params.get("target_id")))
        if method == "commands.repair":
            return self._result(self._command_layer().repair(
                params["building_ids"]))
        if method == "commands.sell":
            return self._result(self._command_layer().sell(
                params["building_ids"]))
        if method == "commands.set_rally":
            return self._result(self._command_layer().set_rally(
                int(params["building_id"]), tuple(params["cell"])))
        if method == "commands.path":
            return self._result(self._command_layer().path(
                params["unit_ids"], [tuple(p) for p in params["points"]],
                loop=bool(params.get("loop", False))))
        if method == "docs.list":
            return [{"name": name, "title": title} for name, (title, _path) in DOCS.items()]
        if method == "docs.read":
            name = params.get("name")
            if not isinstance(name, str) or name not in DOCS:
                raise ValueError(f"unknown document: {name!r}")
            title, path = DOCS[name]
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as error:
                raise ValueError(f"document is unavailable: {name}") from error
            return {"name": name, "title": title, "text": text}
        if method == "observe.units":
            return self._port.query_units(**dict(params))
        if method == "observe.buildings":
            return self._port.query_buildings(**dict(params))
        if method == "observe.game_info":
            return self._port.get_game_info()
        if method == "observe.player_state":
            return self._port.get_player_state()
        if method == "clock.wait_frames":
            return self._port.wait_frames(
                int(params.get("count", 1)), timeout=params.get("timeout"))
        if method == "observe.list_buildable":
            return self._port.list_buildable(**dict(params))
        if method == "observe.production_state":
            return self._port.get_production_state()
        if method == "observe.map_cells":
            return self._port.get_map_cells(
                x=int(params["x"]), y=int(params["y"]),
                width=int(params.get("width", 1)),
                height=int(params.get("height", 1)),
                fields=params.get("fields"))
        if method == "buildings.redeploy":
            return self._port.redeploy_building(
                building_id=int(params["building_id"]), x=int(params["x"]),
                y=int(params["y"]))
        if method == "buildings.unload":
            return self._port.unload_building(building_id=int(params["building_id"]))
        if method == "buildings.primary":
            return self._port.set_primary_factory(
                building_id=int(params["building_id"]))
        if method == "buildings.rally":
            return self._port.set_rally_point(
                building_id=int(params["building_id"]), x=int(params["x"]),
                y=int(params["y"]))
        if method == "superweapon.launch":
            return self._port.launch_superweapon(
                superweapon=int(params["index"]), x=int(params["x"]),
                y=int(params["y"]))
        if method == "superweapon.chronosphere":
            return self._port.launch_chronosphere(
                source_x=int(params["source_x"]), source_y=int(params["source_y"]),
                target_x=int(params["target_x"]), target_y=int(params["target_y"]))
        if method == "orders.move":
            return self._port.order_units_to_cell(
                unit_ids=list(params["unit_ids"]), action="move",
                x=int(params["x"]), y=int(params["y"]))
        if method == "orders.attack_move":
            return self._port.order_units_to_cell(
                unit_ids=list(params["unit_ids"]), action="attack_move",
                x=int(params["x"]), y=int(params["y"]))
        if method == "orders.attack":
            return self._port.order_units_to_target(
                unit_ids=list(params["unit_ids"]), action="attack",
                target_id=int(params["target_id"]))
        if method == "orders.guard":
            return self._port.order_units_to_target(
                unit_ids=list(params["unit_ids"]), action="guard",
                target_id=int(params["target_id"]))
        if method in {"orders.stop", "orders.deploy", "orders.scatter"}:
            return self._port.order_units(
                unit_ids=list(params["unit_ids"]), action=method.split(".")[1])
        if method == "production.produce":
            return self._port.produce(type=str(params["type"]),
                                      count=int(params.get("count", 1)))
        if method == "production.control":
            return self._port.control_production(action=str(params["action"]),
                                                 line=str(params["line"]))
        if method == "production.place":
            return self._port.place_building(type=str(params["type"]),
                                             x=int(params["x"]), y=int(params["y"]))
        if method == "production.place_query":
            return self._port.place_query(type=str(params["type"]),
                                          cells=params["cells"])
        if method == "groups.set":
            return self._port.set_group(name=params["name"],
                                        unit_ids=list(params["unit_ids"]))
        if method == "groups.query":
            return self._port.query_groups()
        if method == "groups.clear":
            return self._port.clear_group(name=params["name"])
        if method == "beacons.place":
            return self._port.place_beacon(cell_x=int(params["cell_x"]),
                                           cell_y=int(params["cell_y"]))
        if method == "beacons.remove":
            return self._port.remove_beacon(slot=params.get("slot"),
                                            cell_x=params.get("cell_x"),
                                            cell_y=params.get("cell_y"))
        if method == "beacons.text":
            return self._port.set_beacon_text(
                text=str(params["text"]), slot=params.get("slot"),
                cell_x=params.get("cell_x"), cell_y=params.get("cell_y"))
        if method == "ui.select":
            self._port.refresh_state(force=True)
            self._port._require_in_game()
            return self._result(self._api_layer().select(
                *[int(i) for i in params["object_ids"]]))
        if method == "ui.click":
            self._port.refresh_state(force=True)
            self._port._require_in_game()
            return self._result(self._api_layer().click(
                tuple(int(v) for v in params["cell"]),
                object_id=params.get("object_id")))
        if method == "ui.set_mode":
            self._port.refresh_state(force=True)
            self._port._require_in_game()
            return self._result(self._api_layer().set_mode(
                str(params["mode"]), bool(params["on"])))
        if method == "events.subscribe":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.subscribe(
                self._client, name=str(params["name"]),
                types=params.get("types"), where=params.get("where"),
                cooldown_frames=int(params.get("cooldown_frames", 0)))
        if method == "events.unsubscribe":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.unsubscribe(self._client, str(params["name"]))
        if method == "events.list":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.list(self._client)
        if method == "notify":
            if self._events is None:
                raise GamePythonError("event notifications are unavailable")
            return self._events.notify(
                self._client, str(params["message"]), params.get("data"))
        if method == "capabilities":
            return method_table()
        raise GamePythonError(f"unknown RPC method: {method}")

    def _start(self) -> None:
        self._workspace.mkdir(parents=True, exist_ok=True)
        if self._prepare_layout:
            (self._workspace / "lib").mkdir(exist_ok=True)
            (self._workspace / "scripts").mkdir(exist_ok=True)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        self._proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "ra2yr_agent.mcp.game_python_worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env,
            cwd=str(self._workspace))
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(json.dumps({
            "type": "init", "workspace": str(self._workspace)}) + "\n")
        self._proc.stdin.flush()
        lines: queue.Queue[str | None] = queue.Queue()
        self._lines = lines
        proc = self._proc

        def reader() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=reader, daemon=True).start()
        self._dead = False
        self._last_used = __import__("time").monotonic()

    def _ensure(self, reset: bool) -> None:
        now = __import__("time").monotonic()
        stale = (self._idle_ttl_s > 0 and
                 now - self._last_used > self._idle_ttl_s)
        if reset or self._proc is None or self._dead or stale:
            self.close()
            self._start()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        self._lines = None
        self._dead = True
        if proc is None:
            return
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass

    def run(self, *, code: str | None, file: str | None,
            timeout_s: float, reset: bool = False) -> dict[str, Any]:
        if (code is None) == (file is None):
            raise ValueError("exactly one of code or file is required")
        timeout = max(1.0, min(float(timeout_s), MAX_TIMEOUT))
        if file is not None:
            path = (self._workspace / file).resolve()
            if path != self._workspace and self._workspace not in path.parents:
                raise ValueError("file must stay inside the workspace")
            file = str(path.relative_to(self._workspace))
        with self._lock:
            self._ensure(reset)
            assert self._proc is not None and self._proc.stdin is not None
            assert self._lines is not None
            self._next_run += 1
            run_id = self._next_run
            self._proc.stdin.write(json.dumps({
                "type": "run", "run_id": run_id, "code": code, "file": file,
            }) + "\n")
            self._proc.stdin.flush()
            deadline = __import__("time").monotonic() + timeout
            while True:
                remaining = deadline - __import__("time").monotonic()
                if remaining <= 0:
                    self.close()
                    return {
                        "status": "timeout", "stdout": "", "stderr": "",
                        "exception": {"type": "Timeout",
                                      "message": "game_python worker timed out"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace), "reset": bool(reset),
                    }
                try:
                    line = self._lines.get(timeout=remaining)
                except queue.Empty:
                    self.close()
                    return {
                        "status": "timeout", "stdout": "", "stderr": "",
                        "exception": {"type": "Timeout",
                                      "message": "game_python worker timed out"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace), "reset": bool(reset),
                    }
                if line is None:
                    self.close()
                    return {
                        "status": "error", "stdout": "", "stderr": "",
                        "exception": {"type": "WorkerExited",
                                      "message": "worker exited without a result"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace), "reset": bool(reset),
                    }
                message = json.loads(line)
                if message.get("type") == "rpc":
                    try:
                        value = self._rpc(message["method"], message.get("params", {}))
                        reply = {"ok": True, "result": value}
                    except Exception as error:  # noqa: BLE001 - report to worker
                        reply = {"ok": False,
                                 "error": f"{type(error).__name__}: {error}"}
                    self._proc.stdin.write(json.dumps(reply) + "\n")
                    self._proc.stdin.flush()
                elif (message.get("type") == "result" and
                      message.get("run_id") == run_id):
                    self._last_used = __import__("time").monotonic()
                    return {
                        "status": "ok" if message.get("ok") else "error",
                        "stdout": message.get("stdout", ""),
                        "stderr": message.get("stderr", ""),
                        "exception": message.get("exception"),
                        "last_call_may_have_submitted": False,
                        "workspace": str(self._workspace), "reset": bool(reset),
                        "api_calls": len(method_table()),
                    }

def workspace_for(home: Path, key: str) -> Path:
    """Per-seat workspace under the agent home state directory."""
    return Path(home) / "state" / "game_python" / "seats" / key
