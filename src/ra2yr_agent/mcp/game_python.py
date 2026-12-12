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
    "visible-object-diff-tests": (
        "可见对象 diff / 对象身份测试用例",
        REPO_ROOT / "docs/engine/ui/visible-object-diff-tests.md"),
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

    def row_of(self, object_id: int, kind: str) -> dict[str, Any]:
        for row in self._port._pool.rows(kind, visible=True):
            if row.get("id") == object_id:
                return row
        raise GamePythonError(f"object {object_id} is not currently observed")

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


class _Sidebar:
    """Resolve a buildable type to its current sidebar cameo."""

    def __init__(self, port) -> None:
        self._port = port

    def resolve(self, type_name: str) -> tuple[dict[str, Any], int]:
        item = self._port._resolve_type(type_name)
        pair = f"{item['abstract_type']}:{item['array_index']}"
        for tab in range(4):
            if pair in self._port.ui_sidebar_cameos(tab=tab):
                return item, tab
        raise GamePythonError(
            f'"{type_name}" has no sidebar cameo right now; '
            "it is unavailable or already being produced")

    def click(self, item: Mapping[str, Any], tab: int, *,
              right_click: bool = False, shift: bool = False) -> Any:
        return self._port.ui_sidebar_cameo(
            tab=tab, item_type=int(item["abstract_type"]),
            item_index=int(item["array_index"]),
            right_click=right_click, shift=shift)


class GamePythonRunner:
    """Persistent worker for one seat; one run at a time.

    The worker process may serve many calls. Files are the durable layer; the
    namespace survives until a reset, timeout, crash, TTL expiry, or close.
    """

    #: Frames to let the engine settle after clearing stale UI state.
    RESET_SETTLE_FRAMES = 5
    #: Commands that click the map or depend on cursor/mode state. Sidebar
    #: operations and ui.* primitives must not be reset implicitly.
    _RESET_BEFORE = frozenset({
        "commands.move", "commands.force_move", "commands.attack",
        "commands.force_attack", "commands.attack_move", "commands.guard",
        "commands.stop", "commands.deploy", "commands.scatter",
        "commands.enter", "commands.path", "commands.repair",
        "commands.sell", "commands.redeploy", "commands.set_rally",
        "commands.primary", "commands.place", "commands.fire",
        "commands.chronosphere", "commands.beacon_place",
        "commands.beacon_remove",
    })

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

    def _emit_event(self, event: str, data: dict) -> None:
        """Record a local UI-source event for this seat without waking by itself."""
        if self._events is None or self._client is None:
            return
        try:
            frame = int(self._port.current_frame()["frame"])
            self._events.handle(self._client, {
                "event": event, "frame": frame, "data": data})
        except Exception:
            pass

    def _api_layer(self) -> GameAPI:
        if self._api is None:
            self._api = GameAPI(self._port._game_commands(), self._port._pool)
        return self._api

    def _command_layer(self) -> GameCommands:
        if self._commands is None:
            self._commands = GameCommands(self._api_layer(),
                                          _ObjectCells(self._port))
        return self._commands

    def _cells(self) -> _ObjectCells:
        return _ObjectCells(self._port)

    def _select(self, object_ids: list[int]) -> Any:
        self._port.refresh_state(force=True)
        self._port._require_in_game()
        return self._api_layer().select(*[int(i) for i in object_ids])

    def _sidebar(self) -> _Sidebar:
        return _Sidebar(self._port)

    def _reset_ui(self) -> None:
        """Right-click once and let the engine clear modes before a command."""
        self._port.ui_right_click()
        self._port.wait_frames(self.RESET_SETTLE_FRAMES, timeout=2)

    def _rpc(self, method: str, params: Mapping[str, Any]) -> Any:
        if method in self._RESET_BEFORE:
            self._reset_ui()
        if method == "commands.move":
            return self._result(self._command_layer().move(
                params["unit_ids"], tuple(params["cell"])))
        if method == "commands.force_move":
            return self._result(self._command_layer().force_move(
                params["object_ids"],
                cell=(tuple(params["cell"]) if params.get("cell") else None),
                target_id=params.get("target_id")))
        if method == "commands.attack":
            return self._result(self._command_layer().attack(
                params["object_ids"], int(params["target_id"])))
        if method == "commands.force_attack":
            return self._result(self._command_layer().force_attack(
                params["object_ids"],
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
                params["building_ids"], on=bool(params.get("on", True))))
        if method == "commands.sell":
            return self._result(self._command_layer().sell(
                params["building_ids"]))
        if method == "commands.set_rally":
            return self._result(self._command_layer().set_rally(
                int(params["building_id"]), tuple(params["cell"])))
        if method in {"commands.stop", "commands.deploy", "commands.scatter"}:
            names = {"commands.stop": "StopObject",
                     "commands.deploy": "DeployObject",
                     "commands.scatter": "ScatterObject"}
            self._select([int(i) for i in params["object_ids"]])
            ui = self._port.ui_command(name=names[method])
            return {"submitted": bool(ui.get("submitted", True)),
                    "outcome": "ok", "changed": bool(ui.get("submitted", True)),
                    "command": names[method], "ui": ui}
        if method == "commands.enter":
            units = [int(i) for i in params["unit_ids"]]
            target = int(params["target_id"])
            self._select(units)
            return self._port.ui_click_object(
                object_id=target, cell=self._cells().cell_of(target))
        if method == "commands.redeploy":
            return self._result(self._command_layer().redeploy(
                int(params["building_id"]), tuple(params["cell"])))
        if method == "commands.primary":
            building = int(params["building_id"])
            self._port.refresh_state(force=True)
            self._port._require_in_game()
            pointer = self._port._pool.resolve_address(
                building, kind="buildings", owned=True)
            observed = self._port._objects.get(pointer)
            if observed is not None and not bool(getattr(
                    observed, "can_be_primary_factory", False)):
                return {"building_id": building, "submitted": False,
                        "outcome": "rejected", "changed": False,
                        "warning": "building type cannot lead a production line; "
                                   "primary factory only applies to production "
                                   "buildings and construction yards"}
            if observed is not None and bool(getattr(observed, "is_primary_factory", False)):
                return {"building_id": building, "submitted": True,
                        "changed": False}
            self._select([building])
            ui = self._port.ui_click_object(
                object_id=building, cell=self._cells().cell_of(building))
            return {"building_id": building, "submitted": True,
                    "changed": True, "ui": self._result(ui)}
        if method == "commands.produce":
            count = int(params.get("count", 1))
            if count < 1:
                raise GamePythonError("count must be at least 1")
            type_name = str(params["type"])
            sidebar = self._sidebar()
            item, tab = sidebar.resolve(type_name)
            before = int(self._port.production_status(type=type_name)["total"])
            for index in range(count):
                sidebar.click(item, tab)
                if index + 1 < count:
                    # One cameo action per frame; sending all clicks in one
                    # frame drops some of them in the engine's UI queue.
                    self._port.wait_frames(1, timeout=2)
            after = None
            try:
                # Wait until the queue stops growing: a click can land after the
                # first increase, so breaking on the first delta undercounts.
                last_total = None
                stable = 0
                for _ in range(20):
                    self._port.wait_frames(2, timeout=2)
                    after = self._port.production_status(type=type_name)
                    total = int(after["total"])
                    if total == last_total:
                        stable += 1
                        if stable >= 3:
                            break
                    else:
                        last_total = total
                        stable = 0
            except Exception as error:  # noqa: BLE001 - submitted, result unknown
                return {"submitted": True, "outcome": "unknown",
                        "changed": None,
                        "details": {"requested": count, "observed": None,
                                    "line": item["line"]},
                        "warning": f"submitted but the queue could not be observed: {error}"}
            observed = int(after["total"]) if after is not None else before
            delta = max(0, observed - before)
            if delta:
                self._emit_event("production_started", {
                    "type_id": type_name, "type_name": type_name,
                    "line": item.get("line", ""), "resumed": False})
            return {"submitted": True, "outcome": "ok", "changed": delta > 0,
                    "details": {"requested": count, "observed": delta,
                                "line": item["line"], "total": observed,
                                "current": after.get("current") if after else None,
                                "queued": after.get("queued") if after else None},
                    "warning": "" if delta >= count else
                               "engine may have ignored extra clicks (limit)"}
        if method in {"commands.pause", "commands.resume", "commands.cancel"}:
            sidebar = self._sidebar()
            type_name = str(params["type"])
            item, tab = sidebar.resolve(type_name)
            status = self._port.production_status(type=type_name)
            if status["total"] == 0:
                self._emit_event("production_refused", {
                    "type_id": type_name, "line": item.get("line", ""),
                    "reason": "not_in_production"})
                raise GamePythonError(
                    f'"{type_name}" is not in production; the cameo would only queue a new item')
            current = status.get("factory_current") or {}
            is_current = bool(status.get("is_current"))
            if method == "commands.cancel" and params.get("all"):
                before_total = int(status["total"])
                if not status.get("paused"):
                    pause_item, pause_tab = (
                        (item, tab) if is_current else
                        sidebar.resolve(str(current.get("type_id") or type_name)))
                    sidebar.click(pause_item, pause_tab, right_click=True)
                    self._port.wait_frames(2, timeout=2)
                cancel_item, cancel_tab = (
                    (item, tab) if is_current else
                    sidebar.resolve(str(current.get("type_id") or type_name)))
                ui = sidebar.click(cancel_item, cancel_tab, right_click=True,
                                   shift=True)
                after = None
                for _ in range(15):
                    self._port.wait_frames(2, timeout=2)
                    after = self._port.production_status(type=type_name)
                    if int(after.get("total") or 0) < before_total:
                        break
                changed = int(after.get("total") or 0) < before_total
                if changed:
                    self._emit_event("production_canceled", {
                        "type_id": type_name, "line": item.get("line", ""),
                        "all": True})
                return {"submitted": True, "outcome": "ok" if changed else "unknown",
                        "changed": changed if changed else None,
                        "paused": bool(after.get("paused")),
                        "total": after.get("total"),
                        "details": {"total_before": before_total,
                                    "total_after": after.get("total")},
                        "warning": "" if changed else
                                   "cancel(all) submitted but not observed within 30 frames; observe later",
                        "ui": self._result(ui)}
            if method == "commands.cancel" and not is_current:
                before_total = int(status["total"])
                ui = sidebar.click(item, tab, right_click=True)
                self._port.wait_frames(2, timeout=2)
                after = self._port.production_status(type=type_name)
                changed = int(after.get("total") or 0) < before_total
                if changed:
                    self._emit_event("production_canceled", {
                        "type_id": type_name, "line": item.get("line", ""),
                        "all": False})
                return {"submitted": True, "outcome": "ok" if changed else "unknown",
                        "changed": changed if changed else None,
                        "paused": bool(after.get("paused")),
                        "total": after.get("total"),
                        "details": {"total_before": before_total,
                                    "total_after": after.get("total")},
                        "warning": "" if changed else
                                   "cancel submitted but not observed within 30 frames; observe later",
                        "ui": self._result(ui)}
            if method == "commands.pause":
                if status.get("paused"):
                    return {"submitted": True, "outcome": "ok",
                            "changed": False, "paused": True}
                ui = sidebar.click(item, tab, right_click=True)
                after = None
                for _ in range(15):
                    self._port.wait_frames(2, timeout=2)
                    after = self._port.production_status(type=type_name)
                    if after.get("paused"):
                        break
                changed = bool(after and after.get("paused"))
                if changed:
                    self._emit_event("production_held", {
                        "type_id": type_name, "line": ""})
                return {"submitted": True,
                        "outcome": "ok" if changed else "unknown",
                        "changed": changed if changed else None,
                        "paused": bool(after and after.get("paused")),
                        "warning": "" if changed else
                                   "pause submitted but not observed within 30 frames; observe later",
                        "ui": self._result(ui)}
            if method == "commands.resume":
                if not status.get("paused"):
                    raise GamePythonError("the line is not paused; left click would queue another item")
                resume_item, resume_tab = (
                    (item, tab) if is_current else
                    sidebar.resolve(str(current.get("type_id") or type_name)))
                ui = sidebar.click(resume_item, resume_tab)
                after = None
                for _ in range(15):
                    self._port.wait_frames(2, timeout=2)
                    after = self._port.production_status(type=type_name)
                    if not after.get("paused"):
                        break
                changed = bool(after is not None and not after.get("paused"))
                if changed:
                    self._emit_event("production_started", {
                        "type_id": type_name, "type_name": type_name,
                        "line": item.get("line", ""), "resumed": True})
                return {"submitted": True,
                        "outcome": "ok" if changed else "unknown",
                        "changed": changed if changed else None,
                        "paused": bool(after and after.get("paused")),
                        "warning": "" if changed else
                                   "resume submitted but not observed within 30 frames; observe later",
                        "ui": self._result(ui)}
            if status.get("ready_to_place") or status.get("paused"):
                ui = sidebar.click(item, tab, right_click=True)
            else:
                sidebar.click(item, tab, right_click=True)
                ui = sidebar.click(item, tab, right_click=True)
            self._port.wait_frames(2, timeout=2)
            after = self._port.production_status(type=type_name)
            changed = int(after.get("total") or 0) < int(status["total"])
            return {"submitted": True, "outcome": "ok" if changed else "unknown",
                    "changed": changed if changed else None,
                    "paused": bool(after.get("paused")),
                    "ready_to_place": bool(after.get("ready_to_place")),
                    "total": after.get("total"),
                    "warning": "" if changed else
                               "cancel submitted but not observed within 30 frames; observe later",
                    "ui": self._result(ui)}
        if method == "commands.place":
            cell = tuple(int(v) for v in params["cell"])
            type_name = str(params["type"])
            status = self._port.production_status(type=type_name)
            if not status.get("ready_to_place"):
                raise GamePythonError(
                    f'"{type_name}" is not ready to place (no completed building)')
            query = self._port.place_query(
                type=type_name, cells=[[cell[0], cell[1]]])
            verdict = next(iter(query.get("verdicts") or ()), {})
            precheck_legal = bool(query["legal"])
            sidebar = self._sidebar()
            item, tab = sidebar.resolve(type_name)
            # The shared command reset has already right-clicked; the READY
            # cameo picks the building up, then the cell click places.
            before = status
            sidebar.click(item, tab)
            self._api_layer().click(cell)
            after = None
            try:
                for _ in range(6):
                    self._port.wait_frames(2, timeout=2)
                    after = self._port.production_status(type=type_name)
                    if (after["total"] < before["total"] or
                            not after.get("ready_to_place")):
                        break
            except Exception as error:  # noqa: BLE001 - submitted, receipt is unknown
                return {"submitted": True, "outcome": "unknown", "placed": None,
                        "changed": None,
                        "cell": {"x": cell[0], "y": cell[1]},
                        "warning": f"placement submitted but the result could not be observed: {error}",
                        "details": {"requested": cell}}
            placed = (after is not None and
                      (after["total"] < before["total"] or
                       not after.get("ready_to_place")))
            warning = ""
            if not placed:
                verdict_text = ""
                if verdict:
                    verdict_text = (
                        f' (proximity={bool(verdict.get("proximity"))}, '
                        f'proximity_extra={bool(verdict.get("proximity_extra"))}, '
                        f'can_place={bool(verdict.get("can_place"))}, '
                        f'precheck_legal={precheck_legal})')
                    red = [row for row in (verdict.get("cells") or ())
                           if not row.get("green")]
                    if red:
                        verdict_text += f', {len(red)} red cell(s)'
                warning = (f"engine did not accept the click{verdict_text}; "
                           "placement mode stays active until ui.right_click()")
            return {"submitted": True, "outcome": "ok" if placed else "rejected",
                    "placed": placed, "changed": placed,
                    "cell": {"x": cell[0], "y": cell[1]},
                    "warning": warning,
                    "details": {"precheck_legal": precheck_legal,
                                "precheck": verdict,
                                "ready_before": bool(before.get("ready_to_place")),
                                "ready_after": (None if after is None else
                                                bool(after.get("ready_to_place"))),
                                "total_before": before["total"],
                                "total_after": None if after is None else after["total"]}}
        if method == "commands.fire":
            if (params.get("cell") is None) == (params.get("target_id") is None):
                raise GamePythonError("exactly one of cell or target_id is required")
            index = int(params["index"])
            self._port.refresh_state(force=True)
            info = self._port.get_game_info()
            player = next((row for row in info.get("players", ())
                           if row.get("current_player")), None)
            powers = (player or {}).get("superweapons") or ()
            power = next((row for row in powers
                          if int(row.get("type", -1)) == index), None)
            if power is None:
                raise GamePythonError(
                    f"no superweapon type {index} is granted to the local player")
            if not power.get("charged"):
                raise GamePythonError(
                    f"superweapon type {index} is not charged yet")
            if index in (3, 4):
                raise GamePythonError(
                    "chronosphere requires commands.chronosphere (two-stage UI)")
            cell = (tuple(int(v) for v in params["cell"])
                    if params.get("cell") else None)
            if cell is None:
                cell = self._cells().cell_of(int(params["target_id"]))
            ui = self._port.ui_superweapon(
                index=index, cell=cell,
                target_id=params.get("target_id"))
            fired = False
            after = None
            try:
                for _ in range(15):
                    self._port.wait_frames(2, timeout=3)
                    self._port.refresh_state(force=True)
                    info = self._port.get_game_info()
                    player = next((row for row in info.get("players", ())
                                   if row.get("current_player")), None)
                    after = next((row for row in
                                  ((player or {}).get("superweapons") or ())
                                  if int(row.get("type", -1)) == index), None)
                    if after is not None and not after.get("charged"):
                        fired = True
                        break
            except Exception as error:  # noqa: BLE001 - submitted, result unknown
                return {"submitted": True, "fired": None,
                        "outcome": "unknown", "changed": None,
                        "warning": f"launch submitted but the charge could not be observed: {error}",
                        "ui": self._result(ui)}
            return {"submitted": True, "fired": fired,
                    "outcome": "ok" if fired else "rejected",
                    "changed": fired,
                    "charged": None if after is None else after.get("charged"),
                    "warning": "" if fired else
                               "no charge was consumed; the click was likely "
                               "consumed by a residual UI mode or an invalid target",
                    "ui": self._result(ui)}
        if method == "commands.chronosphere":
            source = tuple(int(v) for v in params["source"])
            target = tuple(int(v) for v in params["target"])
            if source == target:
                raise GamePythonError("source and target cells must differ")
            self._port.refresh_state(force=True)
            width, height = self._port._map_size
            for label, cell in (("source", source), ("target", target)):
                if (cell[0] < 0 or cell[1] < 0 or
                        cell[0] >= width or cell[1] >= height):
                    raise GamePythonError(f"{label} cell is outside the map")
            info = self._port.get_game_info()
            player = next((row for row in info.get("players", ())
                           if row.get("current_player")), None)
            source_power = next((row for row in
                                 ((player or {}).get("superweapons") or ())
                                 if int(row.get("type", -1)) == 3), None)
            if source_power is None or not source_power.get("charged"):
                raise GamePythonError("Chronosphere is not charged")
            # Use the real player gesture: tab -> cameo -> source -> target.
            # ui_superweapon alone sets 0x11B8 but does not run the cameo's
            # full arming path, so the engine never enters stage 2.
            tab = None
            for candidate in ("armory", "buildings", "infantry", "vehicles"):
                cameos = self._port.ui_sidebar_cameos(tab=candidate)
                if "31:3" in cameos:
                    tab = candidate
                    break
            if tab is None:
                # Standard rules put superweapons on the armory tab; let the
                # cameo click fail visibly if this mod moved it.
                tab = "armory"
            self._port.ui_sidebar_tab(tab=tab)
            first = self._port.ui_sidebar_cameo(
                tab=tab, item_type=31, item_index=3)
            if not first.get("clicked"):
                return {"submitted": False, "fired": False,
                        "outcome": "rejected", "changed": False,
                        "warning": "Chronosphere cameo was not clicked"}
            self._port.ui_click_cell(x=source[0], y=source[1])
            self._port.wait_frames(1, timeout=2)
            self._port.refresh_state(force=True)
            info = self._port.get_game_info()
            player = next((row for row in info.get("players", ())
                           if row.get("current_player")), None)
            source_after_first = next((row for row in
                                       ((player or {}).get("superweapons") or ())
                                       if int(row.get("type", -1)) == 3), None)
            if source_after_first is None or not source_after_first.get("charged"):
                self._port.ui_right_click()
                return {"submitted": True, "fired": False,
                        "outcome": "rejected", "changed": False,
                        "warning": "source click did not leave a charged "
                                   "Chronosphere source"}
            try:
                second = self._port.ui_click_cell(x=target[0], y=target[1])
            except Exception as error:  # noqa: BLE001 - source stage already armed
                try:
                    self._port.ui_right_click()
                except Exception:  # noqa: BLE001 - best effort cancel
                    pass
                return {"submitted": True, "fired": None,
                        "outcome": "unknown", "changed": None,
                        "warning": f"destination click failed after source "
                                   f"activation; no automatic retry: {error}"}
            after = None
            try:
                for _ in range(15):
                    self._port.wait_frames(2, timeout=3)
                    self._port.refresh_state(force=True)
                    info = self._port.get_game_info()
                    player = next((row for row in info.get("players", ())
                                   if row.get("current_player")), None)
                    after = next((row for row in
                                  ((player or {}).get("superweapons") or ())
                                  if int(row.get("type", -1)) == 3), None)
                    if after is not None and not after.get("charged"):
                        break
            except Exception as error:  # noqa: BLE001 - submitted, unknown
                return {"submitted": True, "fired": None,
                        "outcome": "unknown", "changed": None,
                        "warning": f"warp submitted but the charge could not "
                                   f"be observed: {error}"}
            fired = bool(after is not None and not after.get("charged"))
            return {"source": {"x": source[0], "y": source[1]},
                    "target": {"x": target[0], "y": target[1]},
                    "submitted": True, "fired": fired,
                    "outcome": "ok" if fired else "partial",
                    "changed": fired,
                    "charged": None if after is None else after.get("charged"),
                    "warning": "" if fired else
                               "destination was dispatched but the source charge "
                               "was not observed as consumed; do not retry",
                    "first": self._result(first),
                    "second": self._result(second)}
        if method == "commands.beacon_place":
            cell = tuple(int(v) for v in params["cell"])
            ui = self._port.ui_beacon_place(cell)
            return {"submitted": True, "outcome": "ok", "changed": True,
                    "cell": {"x": cell[0], "y": cell[1]},
                    "ui": self._result(ui)}
        if method == "commands.beacon_remove":
            slot = params.get("slot")
            cell = (tuple(int(v) for v in params["cell"])
                    if params.get("cell") else None)
            if slot is None and cell is None:
                raise GamePythonError("pass slot or cell")
            if slot is not None:
                own = [row for row in self._port._own_beacons()
                       if row.get("slot") == slot]
                if not own:
                    raise GamePythonError(f"no local beacon in slot {slot}")
                if cell is None:
                    cell = (int(own[0]["cell_x"]), int(own[0]["cell_y"]))
            ui = self._port.ui_beacon_select(cell)
            deleted = self._port.ui_command(name="Delete")
            return {"submitted": True, "outcome": "ok", "changed": True,
                    "slot": slot, "cell": {"x": cell[0], "y": cell[1]},
                    "ui": self._result(deleted)}
        if method == "commands.beacon_text":
            slot = params.get("slot")
            cell = params.get("cell") or (None, None)
            return self._port.set_beacon_text(
                text=str(params["text"]), slot=slot,
                cell_x=cell[0], cell_y=cell[1])
        if method == "commands.path":
            return self._result(self._command_layer().path(
                params["unit_ids"], list(params["points"]),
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
        if method == "clock.current_frame":
            return self._port.current_frame()
        if method == "clock.wait_frames":
            return self._port.wait_frames(
                int(params.get("count", 1)), timeout=params.get("timeout"))
        if method == "observe.list_buildable":
            return self._port.list_buildable(**dict(params))
        if method == "observe.production_state":
            return self._port.get_production_state()
        if method == "observe.production_status":
            return self._port.production_status(type=str(params["type"]))
        if method == "observe.building_footprint":
            return self._port.building_footprint(id=int(params["id"]))
        if method == "observe.place_query":
            return self._port.place_query(
                type=str(params["type"]), cells=list(params["cells"]))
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
        if method == "ui.click_object":
            return self._port.ui_click_object(
                object_id=int(params["object_id"]),
                cell=tuple(int(v) for v in params["cell"]))
        if method == "ui.command":
            return self._port.ui_command(name=str(params["name"]),
                                         wwkey=int(params.get("wwkey", 0)))
        if method == "ui.sidebar_tab":
            return self._port.ui_sidebar_tab(tab=params["tab"])
        if method == "ui.sidebar_cameos":
            return self._port.ui_sidebar_cameos(tab=params["tab"])
        if method == "ui.sidebar_cameo":
            return self._port.ui_sidebar_cameo(
                tab=params["tab"], item_type=int(params["item_type"]),
                item_index=int(params["item_index"]),
                right_click=bool(params.get("right_click", False)),
                shift=bool(params.get("shift", False)))
        if method == "ui.right_click":
            return self._port.ui_right_click()
        if method == "ui.superweapon":
            return self._port.ui_superweapon(
                index=int(params["index"]),
                cell=tuple(int(v) for v in params["cell"]),
                target_id=params.get("target_id"))
        if method == "ui.beacon_place":
            return self._port.ui_beacon_place(
                tuple(int(v) for v in params["cell"]))
        if method == "ui.beacon_select":
            return self._port.ui_beacon_select(
                tuple(int(v) for v in params["cell"]))
        if method == "ui.beacon_delete":
            return self._port.ui_beacon_delete()
        if method == "ui.path_loop":
            return self._port.ui_path_loop(
                tuple(int(v) for v in params["cell"]))
        if method == "ui.area_guard":
            return self._port.ui_area_guard(
                cell=tuple(int(v) for v in params["cell"]))
        if method == "ui.sequence":
            operations = params["operations"]
            if not isinstance(operations, list):
                raise ValueError("operations must be a list")
            return self._port.ui_sequence(operations=operations)
        if method == "events.subscribe":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.subscribe(
                self._client, name=str(params["name"]),
                types=params.get("types"), where=params.get("where"),
                cooldown_frames=int(params.get("cooldown_frames", 0)),
                wake=bool(params.get("wake", True)))
        if method == "events.unsubscribe":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.unsubscribe(self._client, str(params["name"]))
        if method == "events.list":
            if self._events is None:
                raise GamePythonError("event subscriptions are unavailable")
            return self._events.list(self._client)
        if method == "events.poll":
            if self._events is None:
                raise GamePythonError("event history is unavailable")
            return self._events.poll(
                self._client, after_id=int(params.get("after_id", 0)),
                limit=int(params.get("limit", 100)),
                types=params.get("types"), where=params.get("where"))
        if method == "events.mute":
            if self._events is None:
                raise GamePythonError("event mutes are unavailable")
            return self._events.mute(
                self._client, str(params["name"]),
                on=bool(params.get("on", True)))
        if method == "events.mutes":
            if self._events is None:
                raise GamePythonError("event mutes are unavailable")
            return self._events.list_mutes(self._client)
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
                    }

def workspace_for(home: Path, key: str) -> Path:
    """Per-seat workspace under the agent home state directory."""
    return Path(home) / "state" / "game_python" / "seats" / key
