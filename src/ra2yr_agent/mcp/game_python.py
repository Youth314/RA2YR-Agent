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

from ra2yr_agent.engine_port.errors import ActionError
from ra2yr_agent.game_api import GameAPI
from ra2yr_agent.game_commands import GameCommands
from ra2yr_agent.paths import REPO_ROOT

from .command_receipts import from_error, receipt
from .game_python_spec import WRITE_UI, gate_write, method_table, receipt_write
from ra2yr_agent.seat_lease import SeatBusyError, SeatClosedError

#: How long a write waits for another owner's lease before giving up.
GATE_WAIT_S = 2.0

MAX_TIMEOUT = 120.0

#: Agent-facing documents served read-only; paths stay inside the checkout.
DOCS = {
    "game-python-api": ("game_python API", REPO_ROOT / "docs/engine/ui/game-python-api.md"),
    "event-mechanism-tests": (
        "事件机制测试用例",
        REPO_ROOT / "docs/engine/ui/event-mechanism-tests.md"),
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
            # Every entry of the tab, not just the visible page: a full tab
            # scrolls, and the click path pages to the entry itself.
            if pair in self._port.ui_sidebar_cameos(tab=tab, all_pages=True):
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
                 client: str | None = None, prepare_layout: bool = True,
                 gate: Any | None = None) -> None:
        self._port = port
        self._seat_gate = gate
        self._run_owner: str | None = None
        self._run_exclusive = True
        self._run_lease_held = False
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
        self._rpc_thread: threading.Thread | None = None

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

    def _cells(self) -> _ObjectCells:
        return _ObjectCells(self._port)

    def _unit_batch(self, params: Mapping[str, Any], key: str) -> list[int]:
        """The unit batch argument: explicit IDs or one session group name."""
        group = params.get("group")
        ids = params.get(key)
        if (ids is None) == (group is None):
            raise GamePythonError(f"provide exactly one of {key} or group")
        if group is not None:
            return self._port.group_unit_ids(str(group))
        return [int(value) for value in ids]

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

    @staticmethod
    def _normalize_write(value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        if (value.get("submitted") in {"all", "none", "partial", "unknown"}
                and value.get("executed") in {"all", "none", "partial", "unknown"}):
            return value
        raw_submitted = value.get("submitted")
        if isinstance(raw_submitted, bool):
            submitted = "all" if raw_submitted else "none"
        elif raw_submitted in {"all", "none", "partial", "unknown"}:
            submitted = raw_submitted
        elif "submitted" in value:
            submitted = "unknown"
        else:
            submitted = "all" if value.get("executed") is not False else "none"
        outcome = value.get("outcome")
        raw_executed = value.get("executed")
        if isinstance(raw_executed, bool):
            executed = "all" if raw_executed else "none"
        elif "clicked" in value:
            executed = "all" if value.get("clicked") else "none"
        elif "fired" in value:
            executed = "all" if value.get("fired") else "none"
        else:
            executed = {"ok": "all", "partial": "partial", "rejected": "none",
                        "unknown": "unknown"}.get(
                            outcome, "all" if submitted == "all" else "none")
        reason = value.get("reason")
        if reason is None and outcome == "rejected":
            reason = "rejected"
        if reason is None and outcome == "no_op":
            reason = "no_op"
        details = {key: val for key, val in value.items()
                   if key not in {"submitted", "executed", "changed", "reason",
                                  "dropped", "outcome", "details"}}
        details.update(value.get("details") or {})
        return receipt(submitted=submitted, executed=executed,
                       changed=value.get("changed"), reason=reason,
                       dropped=value.get("dropped") or (), **details)

    def _rpc(self, method: str, params: Mapping[str, Any]) -> Any:
        is_write = receipt_write(method)
        gate = self._seat_gate
        owner = self._run_owner
        lease_here = False
        if gate_write(method) and gate is not None and owner is not None:
            if not self._run_lease_held:
                try:
                    gate.acquire(owner, timeout=GATE_WAIT_S)
                except SeatBusyError as error:
                    if is_write:
                        return receipt(submitted="none", executed="none",
                                       reason="seat_busy",
                                       holder=str(error.holder),
                                       since=float(error.since))
                    raise GamePythonError(f"seat is busy: {error}") from error
                except SeatClosedError as error:
                    if is_write:
                        return receipt(submitted="none", executed="none",
                                       reason="seat_closed", message=str(error))
                    raise GamePythonError(f"seat is closed: {error}") from error
                if self._run_exclusive:
                    # The exclusive run keeps the lease until it ends.
                    self._run_lease_held = True
                else:
                    lease_here = True
        try:
            value = self._dispatch(method, params)
            return self._normalize_write(value) if is_write else value
        except Exception as error:
            if is_write:
                if isinstance(error, GamePythonError):
                    return receipt(submitted="none", executed="none",
                                   reason="command_failed", message=str(error))
                return from_error(error)
            raise
        finally:
            if lease_here and gate is not None and owner is not None:
                gate.release(owner)

    def _dispatch(self, method: str, params: Mapping[str, Any]) -> Any:
        if method in self._RESET_BEFORE:
            try:
                self._reset_ui()
            except Exception:
                return receipt(submitted="none", executed="none",
                               reason="not_sent", reset_failed=True)
        if method == "seat.acquire":
            gate = self._seat_gate
            owner = self._run_owner
            if gate is None or owner is None:
                return {"acquired": True}
            try:
                gate.acquire(owner, timeout=float(params.get("timeout", 2.0)))
            except SeatBusyError as error:
                return {"acquired": False, "holder": str(error.holder),
                        "since": float(error.since)}
            except SeatClosedError as error:
                return {"acquired": False, "closed": True,
                        "reason": str(error)}
            if self._run_exclusive:
                self._run_lease_held = True
            return {"acquired": True}
        if method == "seat.release":
            gate = self._seat_gate
            owner = self._run_owner
            if gate is not None and owner is not None:
                gate.release(owner)
                self._run_lease_held = (
                    gate.snapshot().get("owner") == owner)
            return {"released": True}
        if method == "commands.move":
            return self._result(self._command_layer().move(
                self._unit_batch(params, "unit_ids"), tuple(params["cell"])))
        if method == "commands.force_move":
            return self._result(self._command_layer().force_move(
                self._unit_batch(params, "object_ids"),
                cell=(tuple(params["cell"]) if params.get("cell") else None),
                target_id=params.get("target_id")))
        if method == "commands.attack":
            return self._result(self._command_layer().attack(
                self._unit_batch(params, "object_ids"), int(params["target_id"])))
        if method == "commands.force_attack":
            return self._result(self._command_layer().force_attack(
                self._unit_batch(params, "object_ids"),
                cell=(tuple(params["cell"]) if params.get("cell") else None),
                target_id=params.get("target_id")))
        if method == "commands.attack_move":
            return self._result(self._command_layer().attack_move(
                self._unit_batch(params, "unit_ids"), tuple(params["cell"])))
        if method == "commands.guard":
            return self._result(self._command_layer().guard(
                self._unit_batch(params, "unit_ids"),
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
            self._select(self._unit_batch(params, "object_ids"))
            ui = self._port.ui_command(name=names[method])
            result = self._result(ui)
            submitted = "all" if result.get("submitted", True) else "none"
            executed = ("all" if result.get("executed", result.get("clicked", True))
                        else "none")
            return {"submitted": submitted, "executed": executed,
                    "changed": None, "command": names[method], "ui": result}
        if method == "commands.enter":
            units = self._unit_batch(params, "unit_ids")
            target = int(params["target_id"])
            self._select(units)
            ui = self._result(self._port.ui_click_object(
                object_id=target, cell=self._cells().cell_of(target)))
            clicked = bool(ui.get("clicked", ui.get("submitted", True)))
            return {"submitted": "all" if ui.get("submitted", True) else "none",
                    "executed": "all" if clicked else "none",
                    "changed": None, "ui": ui}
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
                return receipt(submitted="none", executed="none",
                               changed=False, reason="rejected",
                               building_id=building,
                               warning="building type cannot lead a production line")
            if observed is not None and bool(getattr(observed, "is_primary_factory", False)):
                return {"building_id": building, "submitted": False,
                        "changed": False, "reason": "no_op"}
            self._select([building])
            ui = self._result(self._port.ui_click_object(
                object_id=building, cell=self._cells().cell_of(building)))
            clicked = bool(ui.get("clicked", ui.get("submitted", True)))
            return receipt(submitted="all" if ui.get("submitted", True) else "none",
                           executed="all" if clicked else "none",
                           changed=None, building_id=building, ui=ui)
        if method == "commands.produce":
            count = int(params.get("count", 1))
            if count < 1:
                raise GamePythonError("count must be at least 1")
            type_name = str(params["type"])
            sidebar = self._sidebar()
            item, tab = sidebar.resolve(type_name)
            clicks = []
            for index in range(count):
                clicks.append(sidebar.click(item, tab))
                if index + 1 < count:
                    self._port.wait_frames(1, timeout=2)
            # The cameo action reports whether it accepted the click, which is
            # all a UI submission can promise; the line's real state comes from
            # production_status.
            accepted = sum(1 for click in clicks if click.get("clicked", True))
            submitted = ("all" if accepted == count else
                         "none" if accepted == 0 else "partial")
            return receipt(
                submitted=submitted, executed=submitted, changed=None,
                requested=count, accepted=accepted,
                line=item.get("line", ""), type=type_name)
        if method in {"commands.pause", "commands.resume", "commands.cancel",
                      "commands.dequeue"}:
            sidebar = self._sidebar()
            type_name = str(params["type"])
            item, tab = sidebar.resolve(type_name)
            status = self._port.production_status(type=type_name)
            if status["total"] == 0:
                raise ActionError(
                    "not_in_production",
                    f'"{type_name}" is not in production; the cameo would only queue a new item')
            current = status.get("factory_current") or {}
            is_current = bool(status.get("is_current"))
            active_item, active_tab = (
                (item, tab) if is_current else
                sidebar.resolve(str(current.get("type_id") or type_name)))
            paused = bool(status.get("paused"))
            ready = bool(status.get("ready_to_place"))
            if method == "commands.cancel":
                # Right click pauses an active line; only a paused line accepts
                # Shift+right click. A completed building cancels (and refunds)
                # with a single right click instead.
                if ready:
                    ui = sidebar.click(active_item, active_tab, right_click=True)
                else:
                    if not paused:
                        sidebar.click(active_item, active_tab, right_click=True)
                        self._port.wait_frames(2, timeout=2)
                    ui = sidebar.click(active_item, active_tab, right_click=True,
                                       shift=True)
                result = self._result(ui)
                submitted = "all" if result.get("submitted", True) else "none"
                executed = "all" if result.get("clicked", submitted == "all") else "none"
                return receipt(submitted=submitted, executed=executed,
                               changed=None, type=type_name, ready=ready,
                               ui=result)
            if method == "commands.pause":
                if ready:
                    raise ActionError(
                        "not_ready",
                        f'"{type_name}" is ready to place; pausing would cancel '
                        "it and refund the cost, use commands.place")
                if paused:
                    return receipt(submitted="none", executed="none",
                                   changed=False, reason="no_op",
                                   type=type_name)
                ui = sidebar.click(active_item, active_tab, right_click=True)
                result = self._result(ui)
                submitted = "all" if result.get("submitted", True) else "none"
                executed = "all" if result.get("clicked", submitted == "all") else "none"
                return receipt(submitted=submitted, executed=executed,
                               changed=None, type=type_name, paused=True,
                               ui=result)
            if method == "commands.dequeue":
                count = int(params.get("count", 1))
                if count < 1:
                    raise GamePythonError("count must be at least 1")
                queued = int(status.get("queued", 0))
                if queued <= 0:
                    return receipt(submitted="none", executed="none",
                                   changed=False, reason="no_op",
                                   type=type_name, queued=0)
                # Never click past the queue: one more click would cancel the
                # item that is being produced and refund it.
                removed = min(count, queued)
                paused_by_us = False
                if is_current and not paused:
                    # The cameo whose entry owns the factory only suspends on a
                    # right click, so a running line has to pause first; a type
                    # that is merely queued is abandoned by one click.
                    sidebar.click(active_item, active_tab, right_click=True)
                    self._port.wait_frames(2, timeout=2)
                    paused_by_us = True
                ui = {}
                for _ in range(removed):
                    ui = sidebar.click(active_item, active_tab, right_click=True)
                if paused_by_us:
                    self._port.wait_frames(2, timeout=2)
                    sidebar.click(active_item, active_tab)
                result = self._result(ui)
                submitted = "all" if result.get("submitted", True) else "none"
                executed = "all" if result.get("clicked", submitted == "all") else "none"
                return receipt(submitted=submitted, executed=executed,
                               changed=None, type=type_name, removed=removed,
                               queued=queued, paused=paused_by_us,
                               resumed=paused_by_us, ui=result)
            if ready:
                raise ActionError(
                    "not_ready",
                    f'"{type_name}" is ready to place; there is nothing to resume')
            if not paused:
                raise ActionError(
                    "not_ready",
                    "the line is not paused; left click would queue another item")
            ui = sidebar.click(active_item, active_tab)
            result = self._result(ui)
            submitted = "all" if result.get("submitted", True) else "none"
            executed = "all" if result.get("clicked", submitted == "all") else "none"
            return receipt(submitted=submitted, executed=executed,
                           changed=None, type=type_name, resumed=True, ui=result)
        if method == "commands.place":
            cell = tuple(int(v) for v in params["cell"])
            type_name = str(params["type"])
            status = self._port.production_status(type=type_name)
            if not status.get("ready_to_place"):
                raise ActionError(
                    "not_ready",
                    f'"{type_name}" is not ready to place (no completed building)')
            sidebar = self._sidebar()
            item, tab = sidebar.resolve(type_name)
            cameo = sidebar.click(item, tab)
            if not cameo.get("clicked", True):
                return receipt(submitted="none", executed="none",
                               changed=False, reason="not_sent",
                               type=type_name)
            ui = self._result(self._api_layer().click(cell))
            if not ui.get("submitted", True):
                return receipt(submitted="all", executed="none",
                               changed=None, reason="not_sent",
                               cell={"x": cell[0], "y": cell[1]},
                               type=type_name, ui=ui)
            return receipt(
                submitted="all", executed="all", changed=None,
                cell={"x": cell[0], "y": cell[1]},
                type=type_name, ui=ui)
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
                raise ActionError(
                    "not_charged",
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
            result = self._result(ui)
            fired = result.get("fired")
            executed = "all" if result.get("submitted", True) else "none"
            return receipt(submitted=executed, executed=executed,
                           changed=None, fired=fired, charged=None, index=index,
                           cell={"x": cell[0], "y": cell[1]}, ui=result)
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
                raise ActionError("not_charged", "Chronosphere is not charged")
            tab = None
            for candidate in ("armory", "buildings", "infantry", "vehicles"):
                if "31:3" in self._port.ui_sidebar_cameos(tab=candidate):
                    tab = candidate
                    break
            if tab is None:
                raise GamePythonError("Chronosphere cameo is not visible")
            self._port.ui_sidebar_tab(tab=tab)
            first = self._result(self._port.ui_sidebar_cameo(
                tab=tab, item_type=31, item_index=3))
            if not first.get("clicked", first.get("submitted", True)):
                return receipt(submitted="none", executed="none", changed=False,
                               reason="not_sent", source={"x": source[0], "y": source[1]},
                               target={"x": target[0], "y": target[1]}, first=first)
            self._port.ui_click_cell(x=source[0], y=source[1])
            self._port.wait_frames(1, timeout=2)
            try:
                second = self._result(self._port.ui_click_cell(
                    x=target[0], y=target[1]))
            except Exception as error:  # source stage may already be armed
                return receipt(
                    submitted="all", executed="partial", changed=None,
                    reason="transport_unknown",
                    warning=f"destination click failed after source activation: {error}",
                    source={"x": source[0], "y": source[1]},
                    target={"x": target[0], "y": target[1]}, first=first)
            return receipt(
                submitted="all",
                executed="all" if second.get("clicked", second.get("submitted", True))
                else "none",
                changed=None,
                source={"x": source[0], "y": source[1]},
                target={"x": target[0], "y": target[1]},
                first=first, second=second)
        if method == "commands.beacon_place":
            cell = tuple(int(v) for v in params["cell"])
            ui = self._result(self._port.ui_beacon_place(cell))
            submitted = "all" if ui.get("submitted", True) else "none"
            executed = "all" if ui.get("clicked", submitted == "all") else "none"
            return receipt(submitted=submitted, executed=executed, changed=None,
                           cell={"x": cell[0], "y": cell[1]}, ui=ui)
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
            selected = self._result(self._port.ui_beacon_select(cell))
            deleted = self._result(self._port.ui_command(name="Delete"))
            submitted = ("all" if selected.get("submitted", True)
                         and deleted.get("submitted", True) else "none")
            executed = ("all" if selected.get("clicked", selected.get("submitted", True))
                        and deleted.get("executed", deleted.get("clicked", True))
                        else "none")
            return receipt(submitted=submitted, executed=executed, changed=None,
                           slot=slot, cell={"x": cell[0], "y": cell[1]},
                           ui=deleted)
        if method == "commands.beacon_text":
            slot = params.get("slot")
            cell = params.get("cell") or (None, None)
            return self._port.set_beacon_text(
                text=str(params["text"]), slot=slot,
                cell_x=cell[0], cell_y=cell[1])
        if method == "commands.path":
            return self._result(self._command_layer().path(
                self._unit_batch(params, "unit_ids"), list(params["points"]),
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
            timeout = params.get("timeout")
            deadline = getattr(self, "_deadline", None)
            if deadline is not None:
                remaining = max(0.05, deadline - __import__("time").monotonic())
                timeout = remaining if timeout is None else min(float(timeout), remaining)
            return self._port.wait_frames(
                int(params.get("count", 1)), timeout=timeout)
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
            return self._port.ui_sidebar_cameos(
                tab=params["tab"], all_pages=bool(params.get("all_pages", False)))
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
    def run(self, *, code: str | None, file: str | None,
            timeout_s: float, reset: bool = False,
            exclusive: bool = True) -> dict[str, Any]:
        if (code is None) == (file is None):
            raise ValueError("exactly one of code or file is required")
        timeout = max(1.0, min(float(timeout_s), MAX_TIMEOUT))
        if file is not None:
            path = (self._workspace / file).resolve()
            if path != self._workspace and self._workspace not in path.parents:
                raise ValueError("file must stay inside the workspace")
            file = str(path.relative_to(self._workspace))
        with self._lock:
            try:
                return self._run_locked(code=code, file=file, timeout=timeout,
                                        reset=reset, exclusive=exclusive)
            finally:
                owner, self._run_owner = self._run_owner, None
                self._run_lease_held = False
                if self._seat_gate is not None and owner is not None:
                    self._seat_gate.release_all(owner)

    def _run_locked(self, *, code: str | None, file: str | None,
                    timeout: float, reset: bool,
                    exclusive: bool) -> dict[str, Any]:
        if self._rpc_thread is not None and self._rpc_thread.is_alive():
            return {
                "status": "timeout", "stdout": "", "stderr": "",
                "exception": {"type": "Timeout",
                              "message": "previous game_python RPC is still running"},
                "last_call_may_have_submitted": True,
                "workspace": str(self._workspace), "reset": bool(reset),
            }
        self._rpc_thread = None
        self._ensure(reset)
        assert self._proc is not None and self._proc.stdin is not None
        assert self._lines is not None
        self._next_run += 1
        run_id = self._next_run
        self._run_owner = f"run:{run_id}"
        self._run_exclusive = bool(exclusive)
        self._run_lease_held = False
        self._proc.stdin.write(json.dumps({
            "type": "run", "run_id": run_id, "code": code, "file": file,
            "rpc_timeout": timeout,
        }) + "\n")
        self._proc.stdin.flush()
        deadline = __import__("time").monotonic() + timeout
        self._deadline = deadline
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
                remaining = (max(0.1, self._deadline - __import__("time").monotonic())
                             if getattr(self, "_deadline", None) is not None else None)

                rpc_proc = self._proc

                def serve_rpc() -> None:
                    try:
                        value = self._rpc(message["method"],
                                          message.get("params", {}))
                        reply = {"ok": True, "result": value}
                    except Exception as error:  # noqa: BLE001
                        reply = {"ok": False,
                                 "error": f"{type(error).__name__}: {error}"}
                    try:
                        if rpc_proc.stdin is not None:
                            rpc_proc.stdin.write(json.dumps(reply) + "\n")
                            rpc_proc.stdin.flush()
                    except Exception:  # parent may have timed out/closed
                        pass
                    finally:
                        if self._rpc_thread is threading.current_thread():
                            self._rpc_thread = None

                rpc_thread = threading.Thread(target=serve_rpc, daemon=True)
                self._rpc_thread = rpc_thread
                rpc_thread.start()
                rpc_thread.join(remaining)
                if rpc_thread.is_alive():
                    self.close()
                    return {
                        "status": "timeout", "stdout": "", "stderr": "",
                        "exception": {"type": "Timeout",
                                      "message": "game_python RPC timed out"},
                        "last_call_may_have_submitted": True,
                        "workspace": str(self._workspace), "reset": bool(reset),
                    }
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
