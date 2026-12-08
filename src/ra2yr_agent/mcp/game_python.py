"""Parent-side runner for the isolated game_python worker (P1)."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Mapping

from .game_python_spec import method_table

MAX_TIMEOUT = 120.0


class GamePythonError(RuntimeError):
    pass


class GamePythonRunner:
    """Run one code/file payload in a fresh worker and answer its read-only RPCs."""

    def __init__(self, port: Any, workspace: Path) -> None:
        self._port = port
        self._workspace = Path(workspace)

    def _rpc(self, method: str, params: Mapping[str, Any]) -> Any:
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
            addresses = [self._port._pool.resolve_address(int(i))
                         for i in params["object_ids"]]
            return self._port.ui_sequence([
                {"op": "set_selection", "object_addresses": addresses},
            ])
        if method == "ui.click":
            cell = tuple(int(v) for v in params["cell"])
            operation = {"op": "click", "cell": cell}
            if params.get("object_id") is not None:
                operation["object_address"] = self._port._pool.resolve_address(
                    int(params["object_id"]))
            return self._port.ui_sequence([operation])
        if method == "ui.set_mode":
            return self._port.ui_set_mode(mode=str(params["mode"]),
                                          on=bool(params["on"]))
        if method == "capabilities":
            return method_table()
        raise GamePythonError(f"unknown RPC method: {method}")

    def run(self, *, code: str | None, file: str | None,
            timeout_s: float, reset: bool = False) -> dict[str, Any]:
        if (code is None) == (file is None):
            raise ValueError("exactly one of code or file is required")
        timeout = max(1.0, min(float(timeout_s), MAX_TIMEOUT))
        self._workspace.mkdir(parents=True, exist_ok=True)
        (self._workspace / "lib").mkdir(exist_ok=True)
        (self._workspace / "scripts").mkdir(exist_ok=True)
        if file is not None:
            path = (self._workspace / file).resolve()
            if path != self._workspace and self._workspace not in path.parents:
                raise ValueError("file must stay inside the workspace")
            file = str(path.relative_to(self._workspace))
        request = {"code": code, "file": file,
                   "workspace": str(self._workspace)}
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "ra2yr_agent.mcp.game_python_worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env,
            cwd=str(self._workspace))
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(json.dumps(request) + "\n")
        proc.stdin.flush()
        lines: queue.Queue[str | None] = queue.Queue()

        def reader() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        try:
            while True:
                try:
                    line = lines.get(timeout=timeout)
                except queue.Empty:
                    proc.kill()
                    return {
                        "status": "timeout",
                        "stdout": "", "stderr": "",
                        "exception": {"type": "Timeout",
                                      "message": "game_python worker timed out"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace),
                        "reset": bool(reset),
                    }
                if line is None:
                    return {
                        "status": "error",
                        "stdout": "", "stderr": "",
                        "exception": {"type": "WorkerExited",
                                      "message": "worker exited without a result"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace),
                        "reset": bool(reset),
                    }
                message = json.loads(line)
                if message.get("type") == "rpc":
                    try:
                        value = self._rpc(message["method"], message.get("params", {}))
                        reply = {"ok": True, "result": value}
                    except Exception as error:  # noqa: BLE001 - report to worker
                        reply = {"ok": False,
                                 "error": f"{type(error).__name__}: {error}"}
                    proc.stdin.write(json.dumps(reply) + "\n")
                    proc.stdin.flush()
                elif message.get("type") == "result":
                    return {
                        "status": "ok" if message.get("ok") else "error",
                        "stdout": message.get("stdout", ""),
                        "stderr": message.get("stderr", ""),
                        "exception": message.get("exception"),
                        "last_call_may_have_submitted": False,
                        "workspace": str(self._workspace),
                        "reset": bool(reset),
                        "api_calls": len(method_table()),
                    }
        finally:
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass


def workspace_for(home: Path, key: str) -> Path:
    """Per-seat workspace under the agent home state directory."""
    return Path(home) / "state" / "game_python" / "seats" / key
