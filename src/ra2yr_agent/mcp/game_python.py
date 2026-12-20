"""Parent-side runner for the isolated game_python worker (P1)."""

from __future__ import annotations

import collections
import dataclasses
import hashlib
import json
import os
import queue
import secrets
import signal
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ra2yr_agent.engine_port.errors import ActionError
from ra2yr_agent.game_api import GameAPI
from ra2yr_agent.game_commands import GameCommands
from ra2yr_agent.paths import REPO_ROOT
from ra2yr_agent.seat_lease import SeatBusyError, SeatClosedError

from .command_receipts import from_error, receipt
from .game_python_spec import WRITE_UI, gate_write, method_table, receipt_write

#: How long a write waits for another owner's lease before giving up.
GATE_WAIT_S = 2.0

#: Compatibility cap for the synchronous ``game_python`` tool.
MAX_TIMEOUT = 120.0

#: Worker start-up handshake budget.
READY_TIMEOUT_S = 5.0

#: Bounded wait for a terminated worker before SIGKILL.
WORKER_STOP_TIMEOUT_S = 2.0

#: Default hard cap for any run (background or synchronous).
MAX_RUNTIME_S = 1800.0

#: Default per-RPC timeout and grace before an in-flight write poisons the seat.
RPC_TIMEOUT_S = 120.0
RPC_GRACE_S = 5.0

#: How long a terminal run stays readable and how many are kept.
TERMINAL_TTL_S = 600.0
MAX_TERMINAL_RUNS = 16

#: Per-seat concurrent runs. Model runs fail with run_limit when full;
#: callbacks wait for a slot.
MODEL_RUN_LIMIT = 4
CALLBACK_RUN_LIMIT = 2

#: Per-run output buffer bound; older chunks are evicted and reported as lost.
OUTPUT_LIMIT_CHARS = 262144
DEFAULT_READ_BYTES = 65536
MAX_READ_BYTES = 262144
MAX_CHUNK_CHARS = 64 * 1024
STDERR_TAIL_CHARS = 8192
MAX_FRAME_CHARS = 4 * 1024 * 1024

#: Agent-facing documents served read-only; paths stay inside the checkout.
DOCS = {
    "game-python-api": ("game_python API", REPO_ROOT / "docs/engine/ui/game-python-api.md"),
    "event-mechanism-tests": (
        "事件机制测试用例",
        REPO_ROOT / "docs/engine/ui/event-mechanism-tests.md"),
    "event-timeline": ("事件时间线", REPO_ROOT / "docs/mcp/event-timeline.md"),
    "map-render": ("地图图像渲染", REPO_ROOT / "docs/engine/ui/map-render.md"),
}


class GamePythonError(RuntimeError):
    pass


class RunnerClosedError(GamePythonError):
    """The runner is shutting down and accepts no new runs."""


class RunLimitError(RuntimeError):
    """The seat already runs as many runs of this kind as it allows."""

    def __init__(self, kind: str, limit: int,
                 active: list[str] | None = None) -> None:
        self.kind = kind
        self.limit = limit
        self.active = list(active or ())
        super().__init__(
            f"at most {limit} {kind} game_python runs can run at once; "
            f"active: {', '.join(self.active) or 'none'}")


class RunUnknownError(RuntimeError):
    """The run id is unknown or its terminal record has expired."""

    def __init__(self, run_id: Any) -> None:
        self.run_id = run_id
        super().__init__(f"unknown game_python run: {run_id!r}")


@dataclass
class OutputChunk:
    seq: int
    stream: str
    text: str


@dataclass
class RunRecord:
    run_id: str
    request_id: str | None
    workspace: Path
    exclusive: bool
    owner: str
    gate: Any | None
    client: str | None = None
    kind: str = "model"
    callback: str | None = None
    event: dict[str, Any] | None = None
    file: str | None = None
    code_hash: str = ""
    status: str = "running"
    started_at: float = field(default_factory=time.time)
    started_mono: float = field(default_factory=time.monotonic)
    ended_at: float | None = None
    exception: dict[str, Any] | None = None
    chunks: collections.deque = field(default_factory=collections.deque)
    #: 0 until the buffer has actually evicted a chunk; then the first retained
    #: sequence number.
    first_seq: int = 0
    last_seq: int = 0
    text_size: int = 0
    terminal_event: threading.Event = field(default_factory=threading.Event)
    closing: bool = False
    cancelled: bool = False
    cancel_reason: str | None = None
    timed_out: bool = False
    rpc_active: bool = False
    rpc_may_write: bool = False
    rpc_thread: threading.Thread | None = None
    rpc_started: float = 0.0
    rpc_timed_out: bool = False
    rpc_method: str | None = None
    rpc_id: Any = None
    worker_killed: bool = False
    killed_at: float = 0.0
    seat_closed: bool = False
    stderr_tail: str = ""
    runtime_cap_s: float = 0.0
    worker: Any | None = None
    supervisor: threading.Thread | None = None
    run_lease_held: bool = False
    lock: threading.RLock = field(default_factory=threading.RLock)


@dataclass(frozen=True)
class _FrameError:
    message: str


class _Worker:
    """One worker process plus its stdout/stderr reader threads."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self.proc = proc
        self.lines: queue.Queue = queue.Queue()
        self.stderr_lock = threading.Lock()
        self.stderr_tail = ""
        self.reader: threading.Thread | None = None
        self.stderr_thread: threading.Thread | None = None


class _ObjectCells:
    def __init__(self, port) -> None:
        self._port = port
        self._lock = getattr(port, "_state_lock", None)

    def _guard(self):
        return self._lock if self._lock is not None else nullcontext()

    def refresh(self) -> None:
        with self._guard():
            self._port.refresh_state(force=True)
            self._port._require_in_game()

    def validate(self, object_id: int, *, kind: str | None = None,
                 owned: bool = False) -> None:
        with self._guard():
            self._port._pool.resolve_address(object_id, kind=kind, owned=owned)

    def row_of(self, object_id: int, kind: str) -> dict[str, Any]:
        with self._guard():
            for row in self._port._pool.rows(kind, visible=True):
                if row.get("id") == object_id:
                    return row
        raise GamePythonError(f"object {object_id} is not currently observed")

    def cell_of(self, object_id: int):
        with self._guard():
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
    """Run model scripts and callbacks for one seat, each in its own worker.

    A run executes in a fresh worker process and streams output frames to the
    parent. The parent keeps the output buffer, cursor, terminal records,
    timeouts, concurrency admission and the process-group lifecycle; the worker
    only reports frames and results.
    """

    #: Frames to let the engine settle after clearing stale UI state.
    RESET_SETTLE_FRAMES = 5
    #: RPCs that answer from the server side and need no game seat.
    _PORTLESS_METHODS = frozenset({
        "docs.list", "docs.read", "capabilities", "notify", "match_info",
        "seat.acquire", "seat.release",
        # Subscriptions and callbacks live in the server's session state, not
        # in the seat; registering before (or without) a seat is the point.
        "events.list", "events.subscribe", "events.unsubscribe",
        "events.poll", "events.mute", "events.mutes",
        "callbacks.register", "callbacks.unregister", "callbacks.list",
        "callbacks.last",
    })

    @property
    def workspace(self) -> Path:
        """The directory this runner treats as the session's file workspace."""
        return self._workspace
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
                 events: Any | None = None, callbacks: Any | None = None,
                 client: str | None = None, prepare_layout: bool = True,
                 gate: Any | None = None, match_info: Any | None = None,
                 map_source: Any | None = None,
                 max_runtime_s: float = MAX_RUNTIME_S,
                 rpc_timeout_s: float = RPC_TIMEOUT_S,
                 rpc_grace_s: float = RPC_GRACE_S,
                 terminal_ttl_s: float = TERMINAL_TTL_S,
                 max_terminal_runs: int = MAX_TERMINAL_RUNS,
                 max_output_chars: int = OUTPUT_LIMIT_CHARS,
                 model_run_limit: int = MODEL_RUN_LIMIT,
                 callback_run_limit: int = CALLBACK_RUN_LIMIT,
                 on_run_end: Any | None = None) -> None:
        self._port = port
        self._seat_gate = gate
        self._match_info = match_info
        self._map_source = map_source
        self._events = events
        self._callbacks = callbacks
        self._client = client or "<anonymous>"
        self._workspace = Path(workspace)
        # A caller-owned workspace (the session directory) already has its own
        # layout; only the application-owned scratch directory is created here.
        self._prepare_layout = bool(prepare_layout)
        self._max_runtime_s = float(max_runtime_s)
        self._rpc_timeout_s = float(rpc_timeout_s)
        self._rpc_grace_s = float(rpc_grace_s)
        self._terminal_ttl_s = float(terminal_ttl_s)
        self._max_terminal_runs = int(max_terminal_runs)
        self._max_output_chars = max(1, int(max_output_chars))
        self._run_limits = {"model": int(model_run_limit),
                            "callback": int(callback_run_limit)}
        self._on_run_end = on_run_end
        self._lock = threading.RLock()
        self._spawn_lock = threading.Lock()
        self._stdin_lock = threading.Lock()
        self._running: "collections.OrderedDict[str, RunRecord]" = (
            collections.OrderedDict())
        self._terminal_runs: "collections.OrderedDict[str, RunRecord]" = (
            collections.OrderedDict())
        self._request_ids: dict[str, str] = {}
        self._closing = False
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

    def _cells(self) -> _ObjectCells:
        return _ObjectCells(self._port)

    def _state_guard(self):
        lock = getattr(self._port, "_state_lock", None)
        return lock if lock is not None else nullcontext()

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

    def _rpc(self, record: RunRecord, method: str, params: Mapping[str, Any]) -> Any:
        is_write = receipt_write(method)
        if self._port is None and method not in self._PORTLESS_METHODS:
            error = GamePythonError(
                "no game seat is bound: call connect_seat first; only docs.* and "
                "capabilities() work without a seat")
            if is_write:
                return receipt(submitted="none", executed="none",
                               reason="command_failed", message=str(error))
            raise error
        gate = record.gate
        owner = record.owner
        lease_here = False
        if gate_write(method) and gate is not None and owner is not None:
            if not record.run_lease_held:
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
                if record.exclusive:
                    # The exclusive run keeps the lease until it ends.
                    record.run_lease_held = True
                else:
                    lease_here = True
        try:
            if (method in self._PORTLESS_METHODS or
                    method == "clock.wait_frames"):
                guard = nullcontext()
            else:
                # EnginePort is an ordered, single-threaded interface. Parallel
                # runs may each block in wait_frames, but their state and command
                # calls must not overlap on the shared seat.
                guard = self._state_guard()
            with guard:
                value = self._dispatch(record, method, params)
            return self._normalize_write(value) if is_write else value
        except Exception as error:
            translated = self._translate_error(error, read_only=not is_write)
            if is_write:
                if isinstance(translated, GamePythonError):
                    return receipt(submitted="none", executed="none",
                                   reason="command_failed",
                                   message=str(translated))
                return from_error(translated)
            raise translated
        finally:
            if lease_here and gate is not None and owner is not None:
                gate.release(owner)

    @staticmethod
    def _translate_error(error: Exception, *, read_only: bool) -> Exception:
        """Name a stopped or crashed game apart from a missing seat or an RPC fault.

        A refused connection before anything was sent is a fact about the game
        process; an interrupted write may already have been submitted, so its
        receipt stays ``transport_unknown``.
        """
        from ra2yr_agent.engine.ra2yrcpp.client import (RA2YRCppError,
                                                         connection_failure_kind)
        if not isinstance(error, RA2YRCppError):
            return error
        kind = connection_failure_kind(error.__cause__ or error)
        if kind == "refused" or (read_only and kind in ("interrupted", "unavailable")):
            return ActionError(
                "game_not_running",
                "the game process is not running or not reachable (it may have "
                "closed or crashed); ask the user to restart the match, then connect_seat",
                retryable=True)
        return error

    def _dispatch(self, record: "RunRecord", method: str, params: Mapping[str, Any]) -> Any:
        if method in self._RESET_BEFORE:
            try:
                self._reset_ui()
            except Exception:
                return receipt(submitted="none", executed="none",
                               reason="not_sent", reset_failed=True)
        if method == "seat.acquire":
            gate = record.gate
            owner = record.owner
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
            if record.exclusive:
                record.run_lease_held = True
            return {"acquired": True}
        if method == "seat.release":
            gate = record.gate
            owner = record.owner
            if gate is not None and owner is not None:
                gate.release(owner)
                record.run_lease_held = (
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
            with self._state_guard():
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
            with self._state_guard():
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
        if method == "match_info":
            if self._match_info is None:
                raise GamePythonError("match information is unavailable")
            info = self._match_info()
            if not isinstance(info, Mapping):
                raise GamePythonError("match information is unavailable")
            return info
        if method == "map.render":
            if self._map_source is None:
                raise GamePythonError("map rendering is unavailable")
            from ra2yr_agent.map_render.service import MapRenderError, render_map
            try:
                return render_map(self._port, self._workspace, params,
                                  self._map_source)
            except MapRenderError as error:
                raise GamePythonError(str(error)) from error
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
            if record.runtime_cap_s > 0:
                deadline = record.started_mono + record.runtime_cap_s
                remaining = max(0.05, deadline - time.monotonic())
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
        if method == "callbacks.register":
            if self._callbacks is None:
                raise GamePythonError("event callbacks are unavailable")
            return self._callbacks.register(
                self._client, name=params.get("name"),
                file=params.get("file"), workspace=self._workspace,
                types=params.get("types"), where=params.get("where"),
                cooldown_frames=params.get("cooldown_frames", 0),
                timeout_s=params.get("timeout_s"))
        if method == "callbacks.unregister":
            if self._callbacks is None:
                raise GamePythonError("event callbacks are unavailable")
            return self._callbacks.unregister(
                self._client, params.get("name"))
        if method == "callbacks.list":
            if self._callbacks is None:
                raise GamePythonError("event callbacks are unavailable")
            return self._callbacks.list(self._client)
        if method == "callbacks.last":
            if self._callbacks is None:
                raise GamePythonError("event callbacks are unavailable")
            return self._callbacks.last(
                self._client, params.get("name"))
        if method == "notify":
            if self._events is None:
                raise GamePythonError("event notifications are unavailable")
            return self._events.notify(
                self._client, str(params["message"]), params.get("data"),
                urgent=params.get("urgent", False))
        if method == "capabilities":
            return method_table()
        raise GamePythonError(f"unknown RPC method: {method}")

    # -- worker process management -----------------------------------------

    def _spawn_worker(self, run_id: str) -> _Worker:
        self._workspace.mkdir(parents=True, exist_ok=True)
        if self._prepare_layout:
            (self._workspace / "lib").mkdir(exist_ok=True)
            (self._workspace / "scripts").mkdir(exist_ok=True)
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[2])
        # The parent's runless helper only needs the workspace path; the run
        # itself is a separate process group that dies with this run.
        proc = subprocess.Popen(
            [sys.executable, "-u", "-m", "ra2yr_agent.mcp.game_python_worker"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env,
            cwd=str(self._workspace), start_new_session=True)
        assert proc.stdin is not None and proc.stdout is not None
        worker = _Worker(proc)

        def read_stdout() -> None:
            try:
                for line in proc.stdout:
                    if len(line) > MAX_FRAME_CHARS:
                        worker.lines.put(_FrameError("worker frame is too large"))
                        break
                    worker.lines.put(line)
            except Exception:  # noqa: BLE001 - a closed pipe just ends the stream
                pass
            finally:
                worker.lines.put(None)

        def read_stderr() -> None:
            assert proc.stderr is not None
            try:
                for line in proc.stderr:
                    with worker.stderr_lock:
                        worker.stderr_tail = (
                            worker.stderr_tail + line)[-STDERR_TAIL_CHARS:]
            except Exception:  # noqa: BLE001 - a closed pipe just ends the stream
                pass

        worker.reader = threading.Thread(target=read_stdout, daemon=True)
        worker.stderr_thread = threading.Thread(target=read_stderr, daemon=True)
        worker.reader.start()
        worker.stderr_thread.start()
        self._send_frame(worker, {"type": "init",
                                  "workspace": str(self._workspace)})
        deadline = time.monotonic() + READY_TIMEOUT_S
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                tail = self._stderr_snapshot(worker)
                self._dispose_worker(worker)
                raise GamePythonError(
                    "game_python worker did not report ready" +
                    (f"; stderr: {tail.strip()}" if tail.strip() else ""))
            try:
                item = worker.lines.get(timeout=remaining)
            except queue.Empty:
                continue
            if item is None:
                tail = self._stderr_snapshot(worker)
                code = proc.poll()
                self._dispose_worker(worker)
                raise GamePythonError(
                    "game_python worker exited before ready" +
                    (f" (exit code {code})" if code is not None else "") +
                    (f"; stderr: {tail.strip()}" if tail.strip() else ""))
            if isinstance(item, _FrameError):
                self._dispose_worker(worker)
                raise GamePythonError(f"game_python worker: {item.message}")
            try:
                frame = json.loads(item)
            except (TypeError, ValueError):
                self._dispose_worker(worker)
                raise GamePythonError(
                    "game_python worker emitted a non-JSON line before ready")
            if isinstance(frame, Mapping) and frame.get("type") == "ready":
                break
            self._dispose_worker(worker)
            raise GamePythonError("game_python worker sent an unexpected start frame")
        return worker

    def _send_frame(self, worker: _Worker, frame: Mapping[str, Any]) -> bool:
        line = json.dumps(frame, ensure_ascii=True) + "\n"
        with self._stdin_lock:
            try:
                stream = worker.proc.stdin
                if stream is None or worker.proc.poll() is not None:
                    return False
                stream.write(line)
                stream.flush()
                return True
            except (OSError, ValueError):
                return False

    @staticmethod
    def _worker_stderr_tail(worker: _Worker) -> str:
        with worker.stderr_lock:
            return worker.stderr_tail

    @classmethod
    def _stderr_snapshot(cls, worker: _Worker, wait: float = 0.2) -> str:
        """Give the stderr reader a bounded chance to drain before reporting."""
        thread = worker.stderr_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=wait)
        return cls._worker_stderr_tail(worker)

    @staticmethod
    def _signal_worker(proc: subprocess.Popen, sig: int) -> None:
        if proc.poll() is not None:
            return
        if hasattr(os, "killpg"):
            try:
                os.killpg(proc.pid, sig)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            if sig == signal.SIGKILL:
                proc.kill()
            else:
                proc.terminate()
        except OSError:
            pass

    def _dispose_worker(self, worker: _Worker) -> None:
        proc = worker.proc
        if proc.poll() is None:
            self._signal_worker(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=WORKER_STOP_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                self._signal_worker(proc, signal.SIGKILL)
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:  # noqa: BLE001 - best effort cleanup
                pass
        for thread in (worker.reader, worker.stderr_thread):
            if thread is not None and thread.is_alive():
                thread.join(timeout=1.0)

    # -- run state machine -------------------------------------------------

    def _prune_terminal_locked(self) -> None:
        now = time.time()
        while self._terminal_runs:
            run_id, record = next(iter(self._terminal_runs.items()))
            expired = (record.ended_at is not None and
                       now - record.ended_at > self._terminal_ttl_s)
            if not expired and len(self._terminal_runs) <= self._max_terminal_runs:
                break
            self._terminal_runs.popitem(last=False)
            if (record.request_id is not None and
                    self._request_ids.get(record.request_id) == run_id):
                self._request_ids.pop(record.request_id, None)

    @staticmethod
    def _start_payload(record: RunRecord) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": record.run_id, "request_id": record.request_id,
            "status": record.status,
            "workspace": str(record.workspace), "kind": record.kind,
        }
        if record.callback is not None:
            payload["callback"] = record.callback
        return payload

    @staticmethod
    def _current_payload(record: RunRecord) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": record.run_id,
            "request_id": record.request_id,
            "status": record.status,
            "kind": record.kind,
            "callback": record.callback,
            "file": record.file,
            "started_at": record.started_at,
            "exclusive": record.exclusive,
            "workspace": str(record.workspace),
        }
        if record.ended_at is not None:
            payload["ended_at"] = record.ended_at
            payload["exception"] = record.exception
        return payload

    def _running_ids_locked(self, kind: str) -> list[str]:
        return [record.run_id for record in self._running.values()
                if record.kind == kind]

    def _abandon(self, record: RunRecord) -> None:
        """Forget a run that failed before its supervisor started."""
        with self._lock:
            if self._running.get(record.run_id) is record:
                self._running.pop(record.run_id, None)
            if (record.request_id is not None and
                    self._request_ids.get(record.request_id) == record.run_id):
                self._request_ids.pop(record.request_id, None)
        record.terminal_event.set()

    def start(self, *, code: str | None, file: str | None,
              exclusive: bool = False, request_id: str | None = None,
              kind: str = "model", callback: str | None = None,
              event: Mapping[str, Any] | None = None,
              timeout_s: float | None = None) -> dict[str, Any]:
        if (code is None) == (file is None):
            raise ValueError("exactly one of code or file is required")
        if code is not None and not isinstance(code, str):
            raise ValueError("code must be a string")
        if file is not None and not isinstance(file, str):
            raise ValueError("file must be a string")
        if request_id is not None and (
                not isinstance(request_id, str) or not request_id):
            raise ValueError("request_id must be a nonempty string")
        if kind not in self._run_limits:
            raise ValueError("kind must be model or callback")
        if kind == "callback":
            if not isinstance(callback, str) or not callback:
                raise ValueError("callback runs require a callback name")
            if file is None:
                raise ValueError("callback runs require a file")
            if event is not None and not isinstance(event, Mapping):
                raise ValueError("event must be an object")
        elif callback is not None or event is not None:
            raise ValueError("only callback runs take callback and event")
        runtime_cap = self._max_runtime_s
        if timeout_s is not None:
            if (isinstance(timeout_s, bool)
                    or not isinstance(timeout_s, (int, float))
                    or not (timeout_s > 0) or timeout_s != timeout_s):
                raise ValueError("timeout_s must be a positive number")
            runtime_cap = (min(runtime_cap, float(timeout_s))
                           if runtime_cap > 0 else float(timeout_s))
        if file is not None:
            path = (self._workspace / file).resolve()
            if path != self._workspace and self._workspace not in path.parents:
                raise ValueError("file must stay inside the workspace")
            if not path.is_file():
                raise ValueError(f"file does not exist: {file}")
            file = str(path.relative_to(self._workspace))
        with self._lock:
            if self._closing:
                raise RunnerClosedError(
                    "game_python runner is closing and accepts no new runs")
            self._prune_terminal_locked()
            if request_id is not None:
                existing_id = self._request_ids.get(request_id)
                existing = None
                if existing_id is not None:
                    existing = (self._running.get(existing_id) or
                                self._terminal_runs.get(existing_id))
                if existing is not None:
                    return self._start_payload(existing)
                self._request_ids.pop(request_id, None)
            active_ids = self._running_ids_locked(kind)
            limit = self._run_limits[kind]
            if len(active_ids) >= limit:
                raise RunLimitError(kind, limit, active_ids)
            run_id = secrets.token_hex(8)
            while run_id in self._running or run_id in self._terminal_runs:
                run_id = secrets.token_hex(8)
            record = RunRecord(
                run_id=run_id, request_id=request_id,
                workspace=self._workspace, exclusive=bool(exclusive),
                owner=f"run:{run_id}", gate=self._seat_gate,
                client=self._client, kind=kind, callback=callback,
                event=(dict(event) if event is not None else None),
                file=file,
                code_hash=(hashlib.sha256(code.encode("utf-8")).hexdigest()
                           if code is not None else ""),
                started_at=time.time(), started_mono=time.monotonic(),
                runtime_cap_s=runtime_cap)
            self._running[run_id] = record
            if request_id is not None:
                self._request_ids[request_id] = run_id
        # Admission reserved a slot; spawning and the ready handshake happen
        # under a dedicated lock so close() waits for an in-flight spawn.
        with self._spawn_lock:
            try:
                worker = self._spawn_worker(run_id)
            except Exception:
                self._abandon(record)
                raise
            with record.lock:
                record.worker = worker
            sent = self._send_frame(worker, {
                "type": "run", "run_id": run_id,
                "code": code, "file": file,
                "callback": record.callback, "event": record.event})
            if not sent:
                self._abandon(record)
                self._dispose_worker(worker)
                raise GamePythonError("game_python worker is not running")
            # Snapshot the response while the run is certainly still running;
            # a very fast script could finish before the supervisor starts.
            payload = self._start_payload(record)
            thread = threading.Thread(
                target=self._supervise, args=(record, worker), daemon=True,
                name=f"game-python-{run_id}")
            record.supervisor = thread
            thread.start()
        return payload

    def _lookup(self, run_id: str) -> RunRecord:
        with self._lock:
            self._prune_terminal_locked()
            record = (self._running.get(run_id) or
                      self._terminal_runs.get(run_id))
            if record is not None:
                return record
        raise RunUnknownError(run_id)

    def read(self, run_id: str, cursor: int = 0,
             max_bytes: int = DEFAULT_READ_BYTES) -> dict[str, Any]:
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be a nonempty string")
        if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
            raise ValueError("cursor must be a nonnegative integer")
        if (isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or
                max_bytes < 1 or max_bytes > MAX_READ_BYTES):
            raise ValueError(
                f"max_bytes must be an integer between 1 and {MAX_READ_BYTES}")
        record = self._lookup(run_id)
        with record.lock:
            evicted = record.first_seq > 0
            lost = evicted and cursor < record.first_seq
            start_seq = max(cursor, record.first_seq) if evicted else cursor
            selected: list[dict[str, Any]] = []
            spent = 0
            for chunk in record.chunks:
                if chunk.seq < start_seq:
                    continue
                if selected and spent + len(chunk.text) > max_bytes:
                    break
                selected.append({"seq": chunk.seq, "stream": chunk.stream,
                                 "text": chunk.text})
                spent += len(chunk.text)
            if selected:
                next_cursor = selected[-1]["seq"] + 1
            else:
                next_cursor = min(cursor, record.last_seq + 1)
            return {
                "run_id": run_id,
                "chunks": selected,
                "next_cursor": next_cursor,
                "eof": record.status != "running",
                "status": record.status,
                "kind": record.kind,
                "callback": record.callback,
                "exception": record.exception,
                "lost": lost,
                "workspace": str(record.workspace),
            }

    def cancel(self, run_id: str, reason: str | None = None) -> dict[str, Any]:
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be a nonempty string")
        with self._lock:
            self._prune_terminal_locked()
            record = (self._running.get(run_id) or
                      self._terminal_runs.get(run_id))
            if record is None:
                raise RunUnknownError(run_id)
            with record.lock:
                if record.status != "running":
                    return {"run_id": run_id, "outcome": "already-finished",
                            "status": record.status}
                if not record.cancelled:
                    record.cancelled = True
                    record.cancel_reason = (
                        str(reason) if isinstance(reason, str) and reason
                        else None)
                worker = record.worker
            if worker is not None:
                self._kill_worker(record, worker)
            return {"run_id": run_id,
                    "outcome": "cancellation-requested",
                    "status": "running"}

    def cancel_all(self, reason: str | None = None) -> list[dict[str, Any]]:
        """Request cancellation of every active run on this seat."""
        with self._lock:
            records = list(self._running.values())
        results = []
        for record in records:
            try:
                results.append(self.cancel(record.run_id, reason))
            except RunUnknownError:
                pass
        return results

    def current(self, request_id: str | None = None) -> dict[str, Any]:
        if request_id is not None and (
                not isinstance(request_id, str) or not request_id):
            raise ValueError("request_id must be a nonempty string")
        with self._lock:
            self._prune_terminal_locked()
            result: dict[str, Any] = {
                "runs": [self._current_payload(record)
                         for record in self._running.values()],
            }
            if request_id is not None:
                existing_id = self._request_ids.get(request_id)
                record = None
                if existing_id is not None:
                    record = (self._running.get(existing_id) or
                              self._terminal_runs.get(existing_id))
                result["request_id"] = request_id
                result["run_id"] = None if record is None else record.run_id
                result["status"] = "missing" if record is None else record.status
                result["run"] = (None if record is None
                                 else self._current_payload(record))
            return result

    # -- run output, RPC and supervision -----------------------------------

    def _append_chunk(self, record: RunRecord, seq: int, stream: str,
                      text: str) -> None:
        with record.lock:
            if seq <= record.last_seq:
                return
            record.chunks.append(OutputChunk(seq=seq, stream=stream, text=text))
            record.last_seq = seq
            record.text_size += len(text)
            evicted = False
            while (record.text_size > self._max_output_chars and
                   len(record.chunks) > 1):
                dropped = record.chunks.popleft()
                record.text_size -= len(dropped.text)
                evicted = True
            if evicted:
                record.first_seq = (record.chunks[0].seq if record.chunks
                                    else record.last_seq + 1)

    def _accept_output(self, record: RunRecord, frame: Mapping[str, Any]) -> bool:
        seq = frame.get("seq")
        stream = frame.get("stream")
        text = frame.get("text")
        if (isinstance(seq, bool) or not isinstance(seq, int) or seq < 1 or
                stream not in ("stdout", "stderr") or
                not isinstance(text, str)):
            return False
        self._append_chunk(record, seq, str(stream), text)
        return True

    def _drain_output(self, record: RunRecord, worker: _Worker) -> None:
        while True:
            try:
                item = worker.lines.get_nowait()
            except queue.Empty:
                return
            if not isinstance(item, str):
                continue
            try:
                frame = json.loads(item)
            except (TypeError, ValueError):
                continue
            if (isinstance(frame, Mapping) and frame.get("type") == "output"
                    and frame.get("run_id") == record.run_id):
                self._accept_output(record, frame)

    def _kill_worker(self, record: RunRecord, worker: _Worker) -> None:
        with record.lock:
            if record.worker_killed:
                return
            record.worker_killed = True
            record.killed_at = time.monotonic()
        self._signal_worker(worker.proc, signal.SIGTERM)

    def _poison(self, record: RunRecord) -> None:
        with record.lock:
            record.seat_closed = True
        gate = record.gate
        poison = getattr(gate, "poison", None)
        if callable(poison):
            try:
                poison("in-flight write")
            except Exception:  # noqa: BLE001 - a dead gate cannot be poisoned
                pass

    @staticmethod
    def _status_from_flags(record: RunRecord) -> tuple[str, dict[str, Any]]:
        with record.lock:
            if record.timed_out:
                return "timeout", record.exception or {
                    "type": "Timeout",
                    "message": "game_python run exceeded its runtime cap"}
            if record.cancelled:
                message = (f"game_python run cancelled: {record.cancel_reason}"
                           if record.cancel_reason else "game_python run cancelled")
                return "cancelled", record.exception or {
                    "type": "Cancelled", "message": message}
            if record.rpc_timed_out:
                return "error", record.exception or {
                    "type": "RpcTimeout",
                    "message": "game_python RPC timed out",
                    "method": record.rpc_method,
                    "rpc_id": record.rpc_id,
                    "phase": "sent_unknown",
                    "may_have_submitted": bool(record.rpc_may_write),
                    "retryable": not record.rpc_may_write}
            return "error", record.exception or {
                "type": "WorkerExited",
                "message": "game_python worker exited without a result"}

    def _spawn_rpc(self, record: RunRecord, worker: _Worker,
                   frame: Mapping[str, Any]) -> bool:
        method = frame.get("method")
        params = frame.get("params", {})
        if not isinstance(method, str) or not isinstance(params, Mapping):
            return False
        with record.lock:
            if record.rpc_active:
                return False
            rpc_id = frame.get("id")
            thread = threading.Thread(
                target=self._serve_rpc,
                args=(record, worker, method, params, rpc_id),
                daemon=True, name=f"game-python-rpc-{record.run_id}")
            record.rpc_active = True
            # seat.acquire can still leave the lease held after this run
            # ends; treat it like a write when finalizing.
            record.rpc_may_write = (gate_write(method) or
                                    method == "seat.acquire")
            record.rpc_method = method
            record.rpc_id = rpc_id
            record.rpc_thread = thread
            record.rpc_started = time.monotonic()
            record.rpc_timed_out = False
        thread.start()
        return True

    @staticmethod
    def _rpc_error_payload(error: Exception, *, method: str, rpc_id: Any,
                           is_write: bool) -> dict[str, Any]:
        """Describe one RPC failure, including whether it may have submitted."""
        from ra2yr_agent.engine.ra2yrcpp.async_client import (
            RA2YRCppNotSent, RA2YRCppRejected, RA2YRCppUnknown)
        from ra2yr_agent.engine.ra2yrcpp.client import (
            RA2YRCppError, connection_failure_kind)

        code = "rpc_error"
        phase = "unknown"
        may_have_submitted = False
        retryable = False
        if isinstance(error, ActionError):
            code = error.code
            phase = "not_sent"
            retryable = bool(error.retryable)
        elif isinstance(error, SeatBusyError):
            code, phase, retryable = "seat_busy", "not_sent", True
        elif isinstance(error, SeatClosedError):
            code, phase = "seat_closed", "not_sent"
        elif isinstance(error, GamePythonError):
            code, phase, retryable = "unavailable", "not_sent", True
        elif isinstance(error, (ValueError, TypeError)):
            code, phase = "invalid_arguments", "not_sent"
        elif isinstance(error, RA2YRCppNotSent):
            code, phase, retryable = "not_sent", "not_sent", True
        elif isinstance(error, RA2YRCppRejected):
            code, phase = "rejected", "rejected"
        elif isinstance(error, RA2YRCppUnknown):
            code, phase = "transport_unknown", "sent_unknown"
            may_have_submitted = is_write
        elif isinstance(error, RA2YRCppError):
            kind = connection_failure_kind(error.__cause__ or error)
            if kind == "refused":
                code, phase, retryable = "connection_refused", "not_sent", True
            else:
                code = "timeout" if kind == "timeout" else "transport_error"
                phase = "sent_unknown"
                may_have_submitted = is_write
                retryable = not is_write
        elif isinstance(error, TimeoutError):
            code = "timeout"
            if is_write:
                phase, may_have_submitted = "sent_unknown", True
            else:
                phase, retryable = "not_sent", True
        else:
            error_code = getattr(error, "code", None)
            if isinstance(error_code, str) and error_code:
                code, phase = error_code, "not_sent"
            elif is_write:
                phase, may_have_submitted = "sent_unknown", True
        if may_have_submitted:
            retryable = False
        return {
            "type": type(error).__name__,
            "message": str(error),
            "code": code,
            "method": method,
            "rpc_id": rpc_id,
            "phase": phase,
            "may_have_submitted": bool(may_have_submitted),
            "retryable": bool(retryable),
        }

    def _serve_rpc(self, record: RunRecord, worker: _Worker, method: str,
                   params: Mapping[str, Any], rpc_id: Any = None) -> None:
        try:
            value = self._rpc(record, method, params)
            reply: dict[str, Any] = {"ok": True, "result": value}
        except Exception as error:  # noqa: BLE001 - report to the worker
            is_write = gate_write(method) or method == "seat.acquire"
            reply = {"ok": False, "error": self._rpc_error_payload(
                error, method=method, rpc_id=rpc_id, is_write=is_write)}
        # This RPC is finished; release its slot before the worker can see the
        # reply and send the next request. Otherwise that request can race the
        # cleanup and be rejected as a concurrent frame.
        with record.lock:
            if record.rpc_thread is threading.current_thread():
                record.rpc_thread = None
                record.rpc_active = False
                record.rpc_may_write = False
        try:
            self._send_frame(worker, reply)
        except Exception:  # noqa: BLE001 - the worker may already be gone
            pass

    def _supervise(self, record: RunRecord, worker: _Worker) -> None:
        status: str | None = None
        exception: dict[str, Any] | None = None
        dispose = False
        try:
            while True:
                with record.lock:
                    cancel = record.cancelled
                    timed_out = record.timed_out
                    rpc_timed_out = record.rpc_timed_out
                    rpc_thread = record.rpc_thread
                    rpc_active = record.rpc_active
                    rpc_started = record.rpc_started
                    killed = record.worker_killed
                    killed_at = record.killed_at
                now = time.monotonic()
                if cancel and not killed:
                    self._kill_worker(record, worker)
                    with record.lock:
                        killed = record.worker_killed
                        killed_at = record.killed_at
                if (record.runtime_cap_s > 0 and not timed_out and
                        not cancel and not killed and
                        now - record.started_mono >= record.runtime_cap_s):
                    with record.lock:
                        record.timed_out = True
                        if record.exception is None:
                            record.exception = {
                                "type": "Timeout",
                                "message": ("game_python run exceeded "
                                            f"{record.runtime_cap_s:g}s")}
                    self._kill_worker(record, worker)
                    with record.lock:
                        killed = record.worker_killed
                        killed_at = record.killed_at
                rpc_alive = (rpc_active and rpc_thread is not None and
                             rpc_thread.is_alive())
                if (not killed and rpc_alive and not rpc_timed_out and
                        now - rpc_started >= self._rpc_timeout_s):
                    with record.lock:
                        record.rpc_timed_out = True
                        may_write = bool(record.rpc_may_write)
                        if record.exception is None:
                            record.exception = {
                                "type": "RpcTimeout",
                                "message": ("game_python RPC exceeded "
                                            f"{self._rpc_timeout_s:g}s"),
                                "method": record.rpc_method,
                                "rpc_id": record.rpc_id,
                                "phase": "sent_unknown",
                                "may_have_submitted": may_write,
                                "retryable": not may_write,
                            }
                    self._kill_worker(record, worker)
                    with record.lock:
                        killed = record.worker_killed
                        killed_at = record.killed_at
                if killed:
                    self._drain_output(record, worker)
                    status, exception = self._status_from_flags(record)
                    dispose = True
                    break
                if rpc_thread is not None and not rpc_alive:
                    with record.lock:
                        if record.rpc_thread is rpc_thread:
                            record.rpc_thread = None
                            record.rpc_active = False
                if rpc_active and rpc_thread is not None and rpc_alive:
                    # RPC timeouts are checked on the next loop iteration; wait
                    # briefly so the worker can still stream output meanwhile.
                    pass
                try:
                    item = worker.lines.get(timeout=0.02)
                except queue.Empty:
                    continue
                if item is None:
                    with record.lock:
                        cancelled = record.cancelled
                        timed_out_flag = record.timed_out
                        rpc_timeout_flag = record.rpc_timed_out
                    if cancelled:
                        status, exception = self._status_from_flags(record)
                    elif timed_out_flag:
                        status, exception = self._status_from_flags(record)
                    elif rpc_timeout_flag:
                        status, exception = self._status_from_flags(record)
                    else:
                        code = worker.proc.poll()
                        tail = self._stderr_snapshot(worker)
                        message = "game_python worker exited without a result"
                        if code is not None:
                            message += f" (exit code {code})"
                        if tail.strip():
                            message += f"; stderr: {tail.strip()}"
                        status = "error"
                        exception = {"type": "WorkerExited", "message": message}
                    dispose = True
                    break
                if isinstance(item, _FrameError):
                    exception = {"type": "ProtocolError",
                                 "message": item.message}
                    status = "error"
                    self._kill_worker(record, worker)
                    dispose = True
                    break
                try:
                    frame = json.loads(item)
                except (TypeError, ValueError):
                    exception = {
                        "type": "ProtocolError",
                        "message": "game_python worker emitted a non-JSON line"}
                    status = "error"
                    self._kill_worker(record, worker)
                    dispose = True
                    break
                if not isinstance(frame, Mapping):
                    exception = {
                        "type": "ProtocolError",
                        "message": "game_python worker emitted a non-object frame"}
                    status = "error"
                    self._kill_worker(record, worker)
                    dispose = True
                    break
                kind = frame.get("type")
                if kind == "output":
                    if frame.get("run_id") != record.run_id:
                        continue
                    if not self._accept_output(record, frame):
                        exception = {
                            "type": "ProtocolError",
                            "message": "game_python worker emitted a malformed output frame"}
                        status = "error"
                        self._kill_worker(record, worker)
                        dispose = True
                        break
                    continue
                if kind == "rpc":
                    if frame.get("run_id") not in (None, record.run_id):
                        continue
                    if not self._spawn_rpc(record, worker, frame):
                        exception = {
                            "type": "ProtocolError",
                            "message": "game_python worker emitted an invalid or concurrent RPC frame"}
                        status = "error"
                        self._kill_worker(record, worker)
                        dispose = True
                        break
                    continue
                if kind == "result":
                    if frame.get("run_id") != record.run_id:
                        continue
                    ok = bool(frame.get("ok"))
                    status = "ok" if ok else "error"
                    raw_exception = frame.get("exception")
                    exception = (dict(raw_exception)
                                 if isinstance(raw_exception, Mapping)
                                 else None)
                    if status == "error" and exception is None:
                        exception = {"type": "Error",
                                     "message": "game_python run failed"}
                    break
                if kind == "ready":
                    continue
                exception = {
                    "type": "ProtocolError",
                    "message": f"game_python worker emitted an unknown frame: {kind!r}"}
                status = "error"
                self._kill_worker(record, worker)
                dispose = True
                break
        except Exception as error:  # noqa: BLE001 - never leave a run hanging
            exception = {"type": "SupervisorError", "message": str(error)}
            status = "error"
            dispose = True
        finally:
            if status is None:
                status, exception = self._status_from_flags(record)
            self._finalize_run(record, worker, status, exception,
                               dispose=dispose)

    def _finalize_run(self, record: RunRecord, worker: _Worker, status: str,
                      exception: dict[str, Any] | None, *,
                      dispose: bool) -> None:
        with record.lock:
            if record.status != "running":
                return
            rpc_thread = record.rpc_thread
            rpc_may_write = record.rpc_may_write
            rpc_started = record.rpc_started
            cancelled = record.cancelled
            closing = record.closing
            deadline = time.monotonic() + self._rpc_grace_s
            if record.killed_at:
                deadline = min(deadline, record.killed_at + self._rpc_grace_s)
            if cancelled and not closing and rpc_may_write:
                # A cancelled run may still have its write RPC in the game.
                # Let that RPC reach its own completion or timeout instead of
                # closing the seat five seconds after the worker was killed.
                deadline = max(
                    deadline,
                    rpc_started + self._rpc_timeout_s + self._rpc_grace_s)
        # Only an RPC that can mutate the game requires the seat to be closed
        # when it cannot be confirmed finished. A blocked read (for example
        # clock.wait_frames) can simply be abandoned without poisoning the
        # lease for later runs.
        if (rpc_may_write and rpc_thread is not None and
                rpc_thread.is_alive()):
            while rpc_thread.is_alive():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                rpc_thread.join(min(0.05, remaining))
        with record.lock:
            still_active = (
                rpc_may_write and rpc_thread is not None and
                record.rpc_thread is rpc_thread and
                record.rpc_may_write and rpc_thread.is_alive())
        poisoned = False
        if still_active:
            self._poison(record)
            poisoned = True
            if exception is None:
                exception = {
                    "type": "SeatClosed",
                    "message": ("seat write lease poisoned: in-flight write "
                                "did not finish")}
            else:
                exception = dict(exception)
                message = str(exception.get("message") or "")
                exception["message"] = (
                    (message + "; " if message else "") +
                    "seat write lease poisoned: in-flight write did not finish")
        if not poisoned:
            gate = record.gate
            owner = record.owner
            if gate is not None and owner:
                try:
                    gate.release_all(owner)
                except Exception:  # noqa: BLE001 - a dead gate is already gone
                    pass
            with record.lock:
                record.run_lease_held = False
        if dispose or worker.proc.poll() is not None:
            tail = self._stderr_snapshot(worker)
        else:
            tail = self._worker_stderr_tail(worker)
        with record.lock:
            record.stderr_tail = tail
            if record.status != "running":
                return
            if status in {"error", "timeout", "cancelled"} and exception is None:
                exception = {"type": status.capitalize(),
                             "message": "game_python run failed"}
            record.status = status
            record.exception = exception
            record.ended_at = time.time()
        # Each run owns one worker; it is always reaped with the run.
        self._dispose_worker(worker)
        with self._lock:
            if self._running.get(record.run_id) is record:
                self._running.pop(record.run_id, None)
            self._terminal_runs[record.run_id] = record
            self._prune_terminal_locked()
        record.terminal_event.set()
        callback = self._on_run_end
        if callback is not None:
            try:
                callback(record)
            except Exception:  # noqa: BLE001 - a listener must not wedge a run
                pass

    # -- public lifecycle --------------------------------------------------

    def close(self, *, reason: str | None = None) -> None:
        with self._lock:
            self._closing = True
            records = list(self._running.values())
        for record in records:
            with record.lock:
                if record.status == "running":
                    record.cancelled = True
                    record.closing = True
                    if not record.cancel_reason:
                        record.cancel_reason = reason or "runner closed"
                worker = record.worker
            if worker is not None:
                self._kill_worker(record, worker)
        # Wait for any start() that reserved a record but is still spawning,
        # so close() returns only after every worker is accounted for.
        with self._spawn_lock:
            pass
        for record in records:
            record.terminal_event.wait(self._rpc_grace_s + 2.0)
        for record in records:
            with record.lock:
                worker = record.worker
            if worker is not None:
                self._dispose_worker(worker)

    def run(self, *, code: str | None, file: str | None,
            timeout_s: float, exclusive: bool = False) -> dict[str, Any]:
        if (code is None) == (file is None):
            raise ValueError("exactly one of code or file is required")
        timeout = max(1.0, min(float(timeout_s), MAX_TIMEOUT))
        started = self.start(code=code, file=file, exclusive=exclusive)
        run_id = started["run_id"]
        record = self._lookup(run_id)
        finished = record.terminal_event.wait(timeout)
        timed_out = False
        if not finished:
            outcome = None
            try:
                outcome = self.cancel(run_id, reason="timeout")["outcome"]
            except RunUnknownError:
                pass
            record.terminal_event.wait(self._rpc_grace_s + 2.0)
            if record.terminal_event.is_set() and outcome == "already-finished":
                timed_out = False
            else:
                timed_out = True
        with record.lock:
            stdout_parts: list[str] = []
            stderr_parts: list[str] = []
            for chunk in record.chunks:
                if chunk.stream == "stdout":
                    stdout_parts.append(chunk.text)
                else:
                    stderr_parts.append(chunk.text)
            status = record.status
            exception = record.exception
            if timed_out or status == "cancelled":
                status = "timeout"
                if timed_out or exception is None:
                    exception = {"type": "Timeout",
                                 "message": "game_python worker timed out"}
            elif status == "running":
                status = "timeout"
                exception = {"type": "Timeout",
                             "message": "game_python worker timed out"}
            if status == "timeout":
                last_call = True
            elif status == "error" and isinstance(exception, Mapping):
                last_call = exception.get("type") in {
                    "WorkerExited", "ProtocolError", "RpcTimeout",
                    "SupervisorError"}
            else:
                last_call = False
            return {
                "status": status,
                "stdout": "".join(stdout_parts),
                "stderr": "".join(stderr_parts),
                "exception": exception,
                "last_call_may_have_submitted": bool(last_call),
                "workspace": str(record.workspace),
            }


def workspace_for(home: Path, key: str) -> Path:
    """Per-seat workspace under the agent home state directory."""
    return Path(home) / "state" / "game_python" / "seats" / key
