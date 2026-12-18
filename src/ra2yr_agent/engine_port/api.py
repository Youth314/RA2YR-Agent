"""Readable game API: shared frame-keyed observations plus player commands."""

from __future__ import annotations

import functools
import json
import logging
import math
import os
import time
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from typing import Any
from threading import Condition, Lock, RLock, Thread

from ..engine.buildable import (KINDS, LINE_NAMES, LINES, project_buildable,
                                readable_entries)
from ..engine.map import (footprint_cells, project_map_cells,
                          validate_map_area, validate_map_fields)
from ..engine.observations import _cell_coordinates, UNIT_TYPES
from ..engine.state import project_object_row
from ..engine.object_pool import ObjectPool, normalize_owner, validate_query
from ..engine.observations import UNIT_TYPES, QueryValidationError
from ..engine.production import (BUILDING_LINES, MAX_PLACE_CELLS,
                                 project_production)
from ..engine.type_lookup import TYPE_ID, TYPE_NAME, select_type
from ..engine.state import GameStage, project_state
from ..engine.ra2yrcpp.client import RA2YRCppClient, RA2YRCppError
from ..engine.ra2yrcpp.commands import RA2YRCppGameCommands
from ..engine.ra2yrcpp.observations import RA2YRCppObservationReader
from .link import GameLink
from .errors import ActionError
from .groups import GroupRegistry, validate_group_name

LOG = logging.getLogger(__name__)

#: Values used when a caller does not name the connection itself.
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 14521
DEFAULT_TIMEOUT = 5.0


def connect_settings(*, host: str | None = None, port: int | None = None,
                     timeout: float | None = None) -> tuple[str, int, float]:
    """Resolve the connection target: explicit arguments win over the environment."""
    return (
        host if host is not None else os.environ.get("RA2YR_HOST", DEFAULT_HOST),
        int(port if port is not None else os.environ.get("RA2YR_PORT", DEFAULT_PORT)),
        float(timeout if timeout is not None else os.environ.get("RA2YR_TIMEOUT", DEFAULT_TIMEOUT)),
    )

#: How long a command may wait for the engine to show its effect.
COMMAND_TIMEOUT = 6.0
PRODUCTION_ACTIONS = ("suspend", "resume", "cancel_current")
MAX_COUNT = 64
MAX_NOTICE_NAME = 64
#: The engine keeps three beacons per player house and eight houses in total.
BEACON_SLOTS = 3
BEACON_HOUSES = 8
#: Beacon text is a 127-unit UTF-16 string plus its terminator.
BEACON_TEXT_LIMIT = 127
#: Session modes in which the engine broadcasts beacons to the other seats.
MULTIPLAYER_MODES = frozenset({"lan", "internet"})


def _id_batch(ids: Any, field: str, noun: str) -> list[int]:
    """Check a batch's shape before the game sees it; ownership is resolved later."""
    if not isinstance(ids, Sequence) or isinstance(ids, (str, bytes)) or not ids:
        raise ValueError(f"{field} must be a nonempty sequence of unique {noun} IDs")
    values = list(ids)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0
           for value in values):
        raise ValueError(f"{field} must contain nonnegative integers")
    if len(set(values)) != len(values):
        raise ValueError(f"{field} must be unique")
    return values


def _validate_beacon_locator(slot: Any, cell_x: Any, cell_y: Any) -> None:
    """A beacon is named by slot or by cell, never by both and never by half."""
    if slot is not None:
        if isinstance(slot, bool) or not isinstance(slot, int) \
                or not 0 <= slot < BEACON_SLOTS:
            raise ValueError(f"slot must be an integer from 0 to {BEACON_SLOTS - 1}")
        if cell_x is not None or cell_y is not None:
            raise ValueError("provide either slot or cell_x/cell_y, not both")
        return
    if (cell_x is None) != (cell_y is None):
        raise ValueError("provide both cell_x and cell_y, or neither")
    for value, name in ((cell_x, "cell_x"), (cell_y, "cell_y")):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a nonnegative integer cell index")


#: How often the on-demand frame pump probes the game while someone waits.
FRAME_POLL_INTERVAL = 0.05


class FrameWaitCancelled(RuntimeError):
    """The caller cancelled a frame wait before the target frame arrived."""

    code = "wait_cancelled"

    def __init__(self, message: str = "frame wait cancelled") -> None:
        super().__init__(message)


class FrameWaitInterrupted(FrameWaitCancelled):
    """The frame source was closed while a wait was pending."""

    code = "wait_interrupted"


class FrameClockReset(FrameWaitCancelled):
    """An explicit match lifecycle boundary reset the frame clock."""

    code = "frame_clock_reset"

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"frame clock reset: {reason}")


#: Sidebar production tabs, in the order shown by the game. The manual uses
#: Buildings / Armory / Infantry / Vehicles; the internal line names are
#: structures / defense / infantry / vehicles.
SIDEBAR_TABS = ("buildings", "armory", "infantry", "vehicles")
_SIDEBAR_TAB_ALIASES = {
    "building": "buildings", "buildings": "buildings", "structure": "buildings",
    "structures": "buildings", "defense": "armory", "defenses": "armory",
    "armory": "armory", "infantry": "infantry", "units": "vehicles",
    "unit": "vehicles", "vehicle": "vehicles", "vehicles": "vehicles",
}


def _state_locked(method):
    """Serialize a public EnginePort operation on the projection cache.

    ``wait_frames`` and the frame pump stay outside so waiting for the game
    never holds the cache lock.
    """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._state_lock:
            return method(self, *args, **kwargs)
    return wrapper


class _SerializedCommands:
    """Forward command calls under the port's command-channel lock."""

    def __init__(self, inner: Any, lock: Any) -> None:
        self._inner = inner
        self._lock = lock

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._inner, name)
        if not callable(attribute):
            return attribute

        def call(*args, **kwargs):
            with self._lock:
                return attribute(*args, **kwargs)

        return call


def _tab_index(tab: Any) -> int:
    """Accept a manual-facing tab name or the legacy 0..3 index."""
    if isinstance(tab, bool):
        raise ValueError("tab must be a tab name or an integer index 0..3")
    if isinstance(tab, int):
        if 0 <= tab <= 3:
            return tab
        raise ValueError("tab index must be 0..3")
    if isinstance(tab, str):
        name = _SIDEBAR_TAB_ALIASES.get(tab.strip().lower())
        if name is not None:
            return SIDEBAR_TABS.index(name)
    raise ValueError(
        "tab must be one of " + ", ".join(SIDEBAR_TABS) + " or an index 0..3")


class EnginePort:
    """Expose readable observations and player commands; raw protocol stays below."""

    def __init__(self, reader: RA2YRCppObservationReader | None = None,
                 commands: RA2YRCppGameCommands | None = None,
                 notice_sink: Callable[[dict[str, Any]], None] | None = None,
                 *, host: str | None = None, port: int | None = None,
                 timeout: float | None = None) -> None:
        if notice_sink is not None and not callable(notice_sink):
            raise ValueError("notice sink must be callable")
        self._notice_sink = notice_sink
        self._link: GameLink | None = None
        if reader is None:
            host, port, timeout = connect_settings(host=host, port=port, timeout=timeout)
            client = RA2YRCppClient(host=host, port=port, timeout=timeout)
            self._link = GameLink(client)
            reader = RA2YRCppObservationReader(
                client=client, async_provider=self._link.channel)
        self._reader = reader
        self._commands = commands
        self._pool = ObjectPool()
        self._pool_ready = False
        self._pool_signature: tuple | None = None
        self._cache_key: tuple | None = None
        self._last_diff_revision: int | None = None
        self._game_info: dict[str, Any] = {}
        self._player_state: dict[str, Any] = {}
        self._frame = 0
        self._house_pointer = 0
        self._house_index = -1
        self._objects: dict[int, Any] = {}
        self._catalog: dict[int, dict[str, Any]] = {}
        self._type_infos: dict[int, Any] = {}
        self._houses: dict[int, int] = {}
        self._overlay_types: dict[int, Any] = {}
        self._factories: Any = ()
        self._map_data: Any = None
        self._map_size = (0, 0)
        self._event_handlers: list[Callable[[dict[str, Any]], None]] = []
        self._event_lock = RLock()
        self._event_client: Any = None
        self._groups = GroupRegistry()
        self._closed = False
        self._connection = "unknown"
        self._reader_lock = RLock()
        # Production control is a read-modify-write over the same line; tool
        # calls and Actions may arrive from different threads.
        self._production_lock = Lock()
        self._state_lock = RLock()
        self._command_lock = RLock()
        self._frame_lock = Condition()
        self._frame_waiters = 0
        self._frame_pump: Thread | None = None
        self._frame_pumps = 0
        self._frame_generation = 0
        self._frame_generation_reason = ""
        self._frame_probe_error: str | None = None
        self.frame_poll_interval = FRAME_POLL_INTERVAL

    @property
    def connection_state(self) -> str:
        """Last observed transport state; reads update it, no probe is made here."""
        return self._connection

    @property
    def frame(self) -> int:
        """The latest frame any read has observed for this seat."""
        return self._frame

    def current_frame(self) -> dict[str, Any]:
        """Read the live frame without projecting objects or the map."""
        with self._reader_lock:
            generation = self._frame_read_generation()
            value = self._reader.read_value("current_frame").data.current_frame
            frame = int(value)
            # Keep the read and its frame publication ordered against every
            # other reader, so an older snapshot cannot overwrite a newer one
            # and look like a new match.
            self._set_frame(frame, generation=generation)
        return {"frame": frame}

    def _frame_read_generation(self) -> int:
        with self._frame_lock:
            return self._frame_generation

    def _reset_frame_clock(self, reason: str) -> None:
        """Start a new frame clock only for an explicit match boundary."""
        with self._frame_lock:
            self._frame_generation += 1
            self._frame_generation_reason = reason
            self._frame = 0
            self._frame_lock.notify_all()

    def wait_frames(self, count: int, *, timeout: float | None = None,
                    cancel: Any | None = None) -> int:
        """Block until the game frame reaches ``当前帧 + count``; return that frame.

        The pump runs only while at least one waiter exists, so an idle seat does
        no polling. ``cancel`` is any object with ``is_set()``; it raises
        :class:`FrameWaitCancelled`. A timeout raises ``TimeoutError``.
        """
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("count must be a positive integer")
        if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                                    or not math.isfinite(timeout) or timeout <= 0):
            raise ValueError("timeout must be a finite positive number")
        if cancel is not None and not callable(getattr(cancel, "is_set", None)):
            raise ValueError("cancel must expose is_set()")
        with self._frame_lock:
            target = self._frame + count
            generation = self._frame_generation
            self._frame_waiters += 1
            self._start_frame_pump()
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            while True:
                with self._frame_lock:
                    if self._closed:
                        raise FrameWaitInterrupted("frame wait interrupted: frame source closed")
                    if generation != self._frame_generation:
                        raise FrameClockReset(
                            self._frame_generation_reason or "new match")
                    if self._frame >= target:
                        return self._frame
                    if self._frame_probe_error is not None:
                        raise RuntimeError(self._frame_probe_error)
                    if cancel is not None and cancel.is_set():
                        raise FrameWaitCancelled("frame wait cancelled")
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError(
                                f"frame {target} not reached; last frame {self._frame}")
                        self._frame_lock.wait(remaining)
                    else:
                        self._frame_lock.wait()
        finally:
            with self._frame_lock:
                self._frame_waiters -= 1

    def frames(self, *, timeout: float | None = None,
               cancel: Any | None = None) -> Any:
        """Yield once per observed frame advance; cancelling raises."""
        while True:
            yield self.wait_frames(1, timeout=timeout, cancel=cancel)

    def _start_frame_pump(self) -> None:
        """Start the shared pump; caller holds the frame lock."""
        if self._frame_pump is not None and self._frame_pump.is_alive():
            return
        self._frame_pumps += 1
        self._frame_pump = Thread(target=self._frame_pump_loop,
                                  name="ra2yr-frame-pump", daemon=True)
        self._frame_pump.start()

    def _frame_pump_loop(self) -> None:
        while True:
            with self._frame_lock:
                if self._frame_waiters == 0 or self._closed:
                    self._frame_pump = None
                    return
            self._probe_frame()
            time.sleep(self.frame_poll_interval)

    def _probe_frame(self) -> None:
        """Read the current frame without touching the projection cache."""
        try:
            with self._reader_lock:
                generation = self._frame_read_generation()
                state = self._reader.read_value("game_state").data.game_state
                self._connection = "connected"
                self._set_frame(int(state.current_frame), generation=generation)
        except Exception as error:  # noqa: BLE001 - the pump must survive one bad probe
            self._connection = "disconnected"
            with self._frame_lock:
                self._frame_probe_error = f"frame probe failed: {error}"
                self._frame_lock.notify_all()
            return
        with self._frame_lock:
            self._frame_probe_error = None
            self._frame_lock.notify_all()

    def _set_frame(self, frame: int, *, generation: int | None = None) -> bool:
        """Publish an advancing frame; regression alone never resets the match."""
        with self._frame_lock:
            if generation is not None and generation != self._frame_generation:
                return False
            if frame < self._frame:
                return False
            self._frame = frame
            self._frame_lock.notify_all()
            return True

    def _game_commands(self) -> RA2YRCppGameCommands:
        with self._command_lock:
            if self._commands is not None:
                return _SerializedCommands(self._commands, self._command_lock)
            if self._link is None:
                # Injected readers keep owning their own connection lifecycle.
                self._link = GameLink(self._reader.client)
                self._reader._async_provider = self._link.channel
            # A retired channel is replaced, so the command object is per call.
            commands = RA2YRCppGameCommands(
                client=self._reader.client, async_client=self._link.channel())
            return _SerializedCommands(commands, self._command_lock)

    @_state_locked
    def attach_game(self) -> dict[str, Any]:
        """Bind the command channel to the running game instance, explicitly."""
        with self._command_lock:
            if self._link is None:
                self._link = GameLink(self._reader.client)
                self._reader._async_provider = self._link.channel
            result = self._link.attach()
            if result["restarted"]:
                self._forget_match()
            return {**result, "attached": True}

    @_state_locked
    def _forget_match(self) -> None:
        """Drop observations that belong to the instance we just left."""
        self._reset_frame_clock("seat restarted")
        self._pool.reset()
        self._pool_ready = False
        self._pool_signature = None
        self._cache_key = None
        self._last_diff_revision = None
        self._game_info = {}
        self._player_state = {}
        self._objects = {}
        self._factories = ()
        self._type_infos = {}
        self._houses = {}
        self._overlay_types = {}
        self._house_pointer = 0
        self._house_index = -1
        self._map_data = None
        self._map_size = (0, 0)

    def _keep_state(self, state: Any, type_catalog: Any, *,
                    generation: int | None = None) -> None:
        """Retain what later queries need; addresses stay inside this object."""
        self._set_frame(int(state.current_frame), generation=generation)
        self._objects = {obj.pointer_self: obj
                         for obj in getattr(state, "objects", ()) if obj.pointer_self}
        self._factories = getattr(state, "factories", ())
        player = next((house for house in getattr(state, "houses", ())
                       if house.current_player), None)
        self._house_pointer = int(player.self) if player is not None else 0
        self._house_index = int(player.array_index) if player is not None else -1
        self._type_infos = {
            item.pointer_self: item
            for catalog in (getattr(state, "object_types", ()), type_catalog)
            for item in catalog or () if item.pointer_self
        }
        self._houses = {int(house.self): int(house.array_index)
                        for house in getattr(state, "houses", ())
                        if getattr(house, "self", 0)}
        if self._type_infos:
            self._catalog = {
                pointer: {"type_id": getattr(item, "id", ""),
                          "type_name": item.name}
                for pointer, item in self._type_infos.items()
            }
        overlay_types: dict[int, Any] = {}
        for catalog in (getattr(state, "object_types", ()), type_catalog):
            for item in catalog or ():
                if getattr(item, "type", None) != 21:  # AbstractType::OVERLAYTYPE
                    continue
                array_index = getattr(item, "array_index", None)
                if array_index is None:
                    continue
                overlay_types[int(array_index)] = item
        if overlay_types:
            self._overlay_types = overlay_types

    @_state_locked
    def refresh_state(self, *, force: bool = False) -> dict[str, Any]:
        with self._reader_lock:
            generation = self._frame_read_generation()
            result = self._refresh_state(force=force, generation=generation)
        with self._frame_lock:
            # A successful state read proves the frame source is alive; a
            # previous pump error must not wedge every later wait.
            self._frame_probe_error = None
            self._frame_lock.notify_all()
        return result

    def _refresh_state(self, *, force: bool = False,
                       generation: int | None = None) -> dict[str, Any]:
        """Probe game state, fully refresh once per observed frame/roster key.

        The protocol has no frame-only read. Even a cache hit transfers game
        state, but skips map/catalog reads, projection and pool updates. A
        failed probe or full refresh invalidates readiness for the next call.
        """
        if not isinstance(force, bool):
            raise ValueError("force must be a boolean")
        was_ready = self._pool_ready
        self._pool_ready = False
        if not force and self._last_diff_revision is not None and was_ready:
            applied = self._try_apply_object_diff(generation=generation)
            if applied is not None:
                self._pool_ready = True
                return applied
        try:
            state = self._reader.read_value("game_state").data.game_state
        except RA2YRCppError:
            self._connection = "disconnected"
            raise
        self._connection = "connected"
        previous_stage = self._game_info.get("stage")
        if (previous_stage is not None
                and int(previous_stage) == int(GameStage.IN_GAME)
                and int(state.stage) != int(GameStage.IN_GAME)):
            # Leaving the in-game stage is an explicit match boundary. A
            # lower frame number alone is never treated as a new match.
            self._reset_frame_clock("match boundary")
            generation = self._frame_read_generation()
        # Any successful state read is also a clock read. Without this, a
        # stalled pump leaves wait_frames on an old frame even though observe
        # already sees a newer one.
        self._set_frame(int(state.current_frame), generation=generation)
        signature = tuple(sorted((house.self, house.array_index, house.current_player)
                                 for house in state.houses if house.self))
        key = (int(state.stage), state.current_frame, signature)
        if was_ready and not force and key == self._cache_key:
            self._pool_ready = True
            return {"stage": self._game_info["stage"], "frame": self._pool.frame, "refreshed": False}

        # Remember a detected match boundary even if later reads/projection fail.
        if (state.stage in (GameStage.NONE, GameStage.LOADING, GameStage.EXIT_GAME) or
                (self._pool_signature is not None and signature != self._pool_signature) or
                (self._pool.frame is not None and state.current_frame < self._pool.frame)):
            self._pool.reset()
            self._pool_signature = None
            self._cache_key = None
        map_data = None
        type_catalog = ()
        if state.stage == GameStage.IN_GAME:
            try:
                map_data = self._reader.read_value("map_data").data.map_data
            except RA2YRCppError:
                self._connection = "disconnected"
                raise
            if not state.object_types:
                # Upstream includes the type catalog only in the first snapshot.
                initial = self._reader.read_value("initial_game_state").data.initial_game_state
                current_houses = {(house.self, house.array_index) for house in state.houses if house.self}
                initial_houses = {(house.self, house.array_index) for house in initial.houses if house.self}
                if initial.current_frame <= state.current_frame and current_houses == initial_houses:
                    type_catalog = initial.object_types
        game_info, player_state, observed = project_state(state, map_data, type_catalog=type_catalog)
        if game_info["stage"] != GameStage.IN_GAME:
            self._pool.reset()
            self._pool.frame = state.current_frame
            self._pool_signature = None
        else:
            live_addresses = {obj.pointer_self for obj in state.objects
                              if obj.pointer_self and (obj.object_type in UNIT_TYPES or obj.object_type == 6)}
            preserve = {obj.pointer_self for obj in state.objects
                        if obj.pointer_self and
                        (getattr(obj, "in_transport", False) or
                         getattr(obj, "in_limbo", False) or
                         not getattr(obj, "on_map", True))}
            self._pool.update(live_addresses, observed, frame=state.current_frame,
                              player_id=player_state["player"]["house_id"],
                              preserve_addresses=preserve)
            self._pool_signature = signature
        self._game_info = game_info
        self._player_state = player_state
        self._cache_key = key
        self._pool_ready = True
        self._keep_state(state, type_catalog, generation=generation)
        self._map_data = map_data
        self._map_size = ((int(map_data.width), int(map_data.height))
                          if map_data is not None else (0, 0))
        # Establish the diff baseline; the next incremental read must be
        # revision+1 from this snapshot.
        self._last_diff_revision = None
        if state.stage == GameStage.IN_GAME:
            try:
                baseline = self._reader.read_value("object_diff").data.object_diff
                if int(baseline.frame) >= int(state.current_frame):
                    self._last_diff_revision = int(baseline.revision)
            except Exception:  # noqa: BLE001 - diff is an optimization only
                pass
        return {"stage": game_info["stage"], "frame": self._pool.frame, "refreshed": True}

    def _try_apply_object_diff(self, *,
                               generation: int | None = None) -> dict[str, Any] | None:
        """Apply one contiguous ObjectDiff; None means fall back to full."""
        try:
            diff = self._reader.read_value("object_diff").data.object_diff
        except Exception:  # noqa: BLE001 - fall back to full state
            return None
        if (generation is not None and
                generation != self._frame_read_generation()):
            return None
        frame = int(diff.frame)
        revision = int(diff.revision)
        if revision == self._last_diff_revision:
            if frame < self._frame:
                return None
            # Same snapshot was already applied; avoid a needless full refresh
            # when several queries happen within one frame.
            return {"stage": self._game_info.get("stage"), "frame": frame,
                    "refreshed": False}
        if (diff.full or self._last_diff_revision is None or
                revision != self._last_diff_revision + 1 or
                frame < self._frame or self._map_data is None or
                not self._house_index >= 0):
            return None
        if not self._game_info or self._game_info.get("frame") is None:
            return None
        player_id = int(self._house_index)
        rows: list[tuple[str, dict[str, Any]]] = []
        for item in list(diff.added) + list(diff.updated):
            camera = "units"
            if int(item.object_type) == 6:
                camera = "buildings"
            elif int(item.object_type) not in UNIT_TYPES:
                continue
            cell = _cell_coordinates(self._map_data,
                                     int(item.coordinates.x),
                                     int(item.coordinates.y))
            if cell is None:
                continue
            owner = self._houses.get(int(item.pointer_house))
            type_info = self._type_infos.get(int(item.pointer_technotypeclass))
            rows.append((camera, project_object_row(
                item, camera, type_info, owner, player_id, cell)))
        preserve_uids = {
            int(getattr(obj, "unique_id", 0))
            for obj in self._objects.values()
            if int(getattr(obj, "unique_id", 0)) and
            (getattr(obj, "in_transport", False) or
             getattr(obj, "in_limbo", False) or
             not getattr(obj, "on_map", True))
        }
        try:
            self._pool.apply_diff(rows, [int(value) for value in diff.removed],
                                  full=False, frame=frame, player_id=player_id,
                                  preserve_unique_ids=preserve_uids)
        except Exception:  # noqa: BLE001 - pool state must remain consistent
            return None
        self._set_frame(frame, generation=generation)
        self._game_info["frame"] = frame
        if self._player_state:
            self._player_state["frame"] = frame
        self._last_diff_revision = revision
        return {"stage": self._game_info.get("stage"), "frame": frame,
                "refreshed": True}

    @_state_locked
    def get_game_info(self) -> dict[str, Any]:
        """Return phase/frame and public House roster, without private economy."""
        self.refresh_state(force=True)
        return deepcopy(self._game_info)

    @_state_locked
    def get_player_state(self) -> dict[str, Any]:
        """Return the current player's own economy and identity, or player=None."""
        self.refresh_state(force=True)
        return deepcopy(self._player_state)

    @_state_locked
    def list_buildable(
        self, *, include_unavailable: bool = False, kind: str | None = None,
        line: str | None = None, fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """Return the types the engine lets the local player build now."""
        if not isinstance(include_unavailable, bool):
            raise ValueError("include_unavailable must be a boolean")
        if kind is not None and kind not in KINDS:
            raise ValueError("kind must be one of: " + ", ".join(KINDS))
        if line is not None and line not in LINES:
            raise ValueError("line must be one of: " + ", ".join(LINES))
        self.refresh_state()
        frame = self._frame
        with self._reader_lock:
            response = self._reader.list_buildable(include_unavailable=include_unavailable)
        result = project_buildable(response, kind=kind, line=line, fields=fields)
        result["frame"] = frame
        return result

    @_state_locked
    def get_production_state(self) -> dict[str, Any]:
        """Report the six production lines of the current player."""
        self.refresh_state(force=True)
        return {"frame": self._frame, "lines": self._production_rows()}

    def _production_rows(self) -> list[dict[str, Any]]:
        return project_production(self._factories, self._objects, self._catalog,
                                  house_pointer=self._house_pointer)

    @_state_locked
    def _require_in_game(self) -> None:
        if (self._game_info.get("stage") is not GameStage.IN_GAME
                or self._house_pointer == 0):
            raise ActionError(
                "not_in_game",
                "no active match; wait for in_game before issuing commands",
                retryable=True)

    def _find_type(self, requested: str) -> dict[str, Any] | None:
        """Look the type up in the engine's own buildable list.

        The list omits permanently unbuildable types even with
        ``include_unavailable``; a missing entry therefore cannot distinguish a
        wrong name from unmet prerequisites or tech level, so callers that poll
        decide for themselves whether a miss is an error.
        """
        with self._reader_lock:
            response = self._reader.list_buildable(include_unavailable=True)
        matches = select_type(readable_entries(response), requested,
                              fields=(TYPE_ID, TYPE_NAME))
        if len(matches) > 1:
            candidates = ", ".join(
                sorted(str(item.get(TYPE_ID) or item.get(TYPE_NAME))
                       for item in matches))
            raise ValueError(
                f'type "{requested}" is ambiguous ({candidates}); use a type_id')
        return matches[0] if matches else None

    def _resolve_type(self, requested: str) -> dict[str, Any]:
        item = self._find_type(requested)
        if item is None:
            raise ValueError(
                f'"{requested}" is not in this player\'s current buildable list; '
                "check the name, or whether its prerequisites and tech level are "
                "met; list_buildable(include_unavailable=true) omits permanently "
                "unbuildable types")
        return item

    def _line_row(self, line: str) -> dict[str, Any]:
        return next(row for row in self._production_rows() if row["line"] == line)

    @_state_locked
    def production_status(self, *, type: str) -> dict[str, Any]:
        """Report one type's real production state across owned factories.

        ``get_production_state`` attributes a factory to a line only through
        the house's primary-factory pointers, so it can hide an active line.
        This scan uses the factories' current/queued types directly.
        """
        item = self._find_type(type)
        if item is None:
            # A poll must not break on a typo or a permanently unbuildable
            # type; the row says the type is not listed and nothing is running.
            return {"type": type, "type_id": None, "line": None,
                    "has_factory": False, "current": None,
                    "factory_current": None, "is_current": False,
                    "queued": 0, "total": 0, "paused": False,
                    "on_hold": False, "ready_to_place": False, "listed": False}
        self.refresh_state(force=True)
        matches = []
        for factory in self._factories:
            if int(getattr(factory, "owner", 0)) != self._house_pointer:
                continue
            current_entry = None
            pointer = int(getattr(factory, "object", 0) or 0)
            entry = self._objects.get(pointer)
            if entry is not None:
                current_entry = self._catalog.get(int(entry.pointer_technotypeclass))
            target_current = (current_entry if current_entry is not None and
                              self._same_type(current_entry, item) else None)
            queued = 0
            for queued_pointer in getattr(factory, "queued_objects", ()):
                candidate = self._catalog.get(int(queued_pointer))
                if candidate and self._same_type(candidate, item):
                    queued += 1
            if target_current is not None or queued:
                matches.append((factory, current_entry, target_current, queued))
        if not matches:
            return {"type_id": item["type_id"], "line": item["line"],
                    "has_factory": False, "current": None,
                    "factory_current": None, "is_current": False,
                    "queued": 0, "total": 0, "paused": False,
                    "on_hold": False, "ready_to_place": False, "listed": True}
        factory, current_entry, current, queued = next(
            (match for match in matches if match[2] is not None), matches[0])
        total = sum((1 if match[2] is not None else 0) + match[3]
                    for match in matches)
        completed = bool(getattr(factory, "completed", False))
        ready = bool(completed and current is not None and item["kind"] == "building")
        return {
            "type_id": item["type_id"],
            "line": LINE_NAMES.get(int(getattr(factory, "line", 0)), item["line"]),
            "has_factory": True,
            "current": (None if current is None else
                        {"type_id": current["type_id"],
                         "type_name": current.get("type_name")}),
            "factory_current": (None if current_entry is None else
                                {"type_id": current_entry["type_id"],
                                 "type_name": current_entry.get("type_name")}),
            "is_current": current is not None,
            "queued": int(queued),
            "total": int(total),
            "paused": bool(getattr(factory, "is_suspended", False) and not ready),
            "on_hold": bool(getattr(factory, "on_hold", False)),
            "ready_to_place": ready,
            "listed": True,
        }

    @staticmethod
    def _same_type(entry: Mapping[str, Any], item: Mapping[str, Any]) -> bool:
        return (entry.get("type_id") in (item.get("type_id"), item.get("type_name"))
                or entry.get("type_name") in (item.get("type_id"), item.get("type_name")))

    @_state_locked
    def produce(self, *, type: str, count: int = 1) -> dict[str, Any]:
        """Queue one type; units queue up behind the current item, buildings do not."""
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= MAX_COUNT:
            raise ValueError(f"count must be an integer from 1 to {MAX_COUNT}")
        self.refresh_state()
        self._require_in_game()
        item = self._resolve_type(type)
        if not item["available"]:
            raise ActionError(
                "type_unavailable",
                f'"{item["type_id"]}" is temporarily unavailable to the engine; '
                "the engine decides the reason (build limit, power, or another "
                "production restriction)",
                retryable=True)
        if item["kind"] == "building":
            if count != 1:
                raise ValueError("buildings are produced one at a time; count must be 1")
            current = self._line_row(item["line"])["current"]
            if current is not None:
                raise ValueError(
                    f'{item["line"]} line is busy with "{current["type_name"]}" '
                    f'({current["progress"]}/{current["total"]}); '
                    "place or cancel it first")
        try:
            response = self._game_commands().production_control(
                action="produce", pointer=item["pointer_self"],
                array_index=item["array_index"], abstract_type=item["abstract_type"],
                count=count, queue=item["kind"] != "building")
        except RA2YRCppError as exc:
            raise ActionError("command_failed", str(exc), retryable=False) from exc
        return {
            "line": item["line"],
            "type_id": item["type_id"],
            "type_name": item["type_name"],
            "requested": count,
            "enqueued": int(response.accepted),
            "cost_each": item["cost"],
        }

    @_state_locked
    def place_query(self, *, type: str, cells: list[list[int]]) -> dict[str, Any]:
        """Check candidate cells with the engine without placing anything."""
        if not isinstance(cells, (list, tuple)) or not cells:
            raise ValueError("cells must be a nonempty list of [x, y] pairs")
        if len(cells) > MAX_PLACE_CELLS:
            raise ValueError(f"at most {MAX_PLACE_CELLS} cells per query")
        checked: list[tuple[int, int]] = []
        for value in cells:
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                raise ValueError("each cell must be an [x, y] pair")
            cell_x, cell_y = value
            for coordinate, name in ((cell_x, "x"), (cell_y, "y")):
                if (isinstance(coordinate, bool) or not isinstance(coordinate, int)
                        or coordinate < 0):
                    raise ValueError(f"{name} must be a nonnegative integer cell index")
            checked.append((cell_x, cell_y))
        self.refresh_state()
        self._require_in_game()
        item = self._resolve_type(type)
        if item["kind"] != "building":
            raise ValueError(f'"{item["type_id"]}" is not a building and cannot be placed')
        width, height = self._map_size
        if width > 0 and height > 0:
            inside = [cell for cell in checked
                      if cell[0] < width and cell[1] < height]
            outside = [cell for cell in checked
                       if cell[0] >= width or cell[1] >= height]
        else:
            inside, outside = checked, []
        answer = self._game_commands().place_query(
            house_pointer=self._house_pointer,
            type_pointer=item["pointer_self"], cells=inside) if inside else {
                "legal": [], "verdicts": []}
        by_cell = {(int(row["cell"]["x"]), int(row["cell"]["y"])): row
                   for row in answer["verdicts"]}
        verdicts = []
        for cell in checked:
            if cell in outside:
                verdicts.append({"cell": {"x": cell[0], "y": cell[1]},
                                 "proximity": False, "proximity_extra": False,
                                 "can_place": False, "cells": []})
            else:
                verdicts.append(by_cell.get(cell, {
                    "cell": {"x": cell[0], "y": cell[1]},
                    "proximity": False, "proximity_extra": False,
                    "can_place": False, "cells": []}))
        return {
            "frame": self._frame,
            "type_id": item["type_id"],
            "type_name": item["type_name"],
            "legal": [{"x": x, "y": y} for x, y in answer["legal"]],
            "verdicts": verdicts,
        }

    @_state_locked
    def place_building(self, *, type: str, x: int, y: int) -> dict[str, Any]:
        """Place a finished building on the caller-chosen cell."""
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state()
        self._require_in_game()
        item = self._resolve_type(type)
        if item["kind"] != "building":
            raise ValueError(f'"{item["type_id"]}" is not a building and cannot be placed')
        factory = self._ready_factory(item)
        if factory is None:
            raise ActionError(
                "command_failed",
                f'no completed "{item["type_id"]}" is waiting to be placed',
                retryable=True)
        building = self._objects.get(factory.object)
        if building is None:
            raise ValueError("the completed building is missing from the observation")
        commands = self._game_commands()
        answer = commands.place_query(house_pointer=self._house_pointer,
                                      type_pointer=item["pointer_self"],
                                      cells=[(x, y)])
        if (x, y) not in answer["legal"]:
            verdict = next((v for v in answer["verdicts"]
                            if (v["cell"]["x"], v["cell"]["y"]) == (x, y)), None)
            detail = "" if verdict is None else (
                f' (proximity={verdict["proximity"]}, '
                f'proximity_extra={verdict["proximity_extra"]}, '
                f'can_place={verdict["can_place"]})')
            raise ActionError(
                "cell_unavailable",
                f'cell ({x}, {y}) does not accept "{item["type_id"]}"{detail}',
                retryable=True)
        commands.place_building(building=building, pointer=factory.object, cell=(x, y))
        placed = self._wait_for_release(item, factory.object)
        return {
            "type_id": item["type_id"],
            "type_name": item["type_name"],
            "cell": {"x": x, "y": y},
            "position": {"x": x * 256 + 128, "y": y * 256 + 128},
            "placed": placed,
        }

    def _ready_factory(self, item: dict[str, Any]) -> Any:
        for factory in self._factories:
            if factory.owner != self._house_pointer or not factory.completed:
                continue
            entry = self._objects.get(factory.object)
            if entry is None:
                continue
            found = self._catalog.get(entry.pointer_technotypeclass) or {}
            if item["type_id"] in (found.get("type_id"), found.get("type_name")):
                return factory
        return None

    def _wait_for_release(self, item: dict[str, Any], pointer: int,
                          timeout: float = COMMAND_TIMEOUT) -> bool:
        """Wait until the factory stops holding the completed building."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with self._reader_lock:
                    state = self._reader.read_value("game_state").data.game_state
            except RA2YRCppError:
                self._connection = "disconnected"
                raise
            self._connection = "connected"
            factory = next(
                (f for f in state.factories
                 if f.owner == self._house_pointer
                 and LINE_NAMES.get(int(f.line)) == item["line"]), None)
            if factory is None or factory.object != pointer:
                return True
            time.sleep(0.2)
        return False

    @_state_locked
    def control_production(self, *, action: str, line: str) -> dict[str, Any]:
        """Pause, resume, or cancel the item in production on one line."""
        if action not in PRODUCTION_ACTIONS:
            raise ValueError("action must be one of: " + ", ".join(PRODUCTION_ACTIONS))
        if line not in LINES:
            raise ValueError("line must be one of: " + ", ".join(LINES))
        with self._production_lock:
            self.refresh_state()
            self._require_in_game()
            row = self._line_row(line)
            current = row["current"]
            if current is None:
                raise ValueError(f"the {line} line is not building anything")
            desired = action == "suspend"
            if action in ("suspend", "resume"):
                if row["ready_to_place"]:
                    raise ValueError(
                        f"the {line} line has a completed building waiting for placement")
                if bool(row["paused"]) == desired:
                    return {**row, "changed": False}
            item = self._resolve_type(current["type_id"] or current["type_name"])
            arguments = {"action": action, "line": line,
                         "pointer": item["pointer_self"],
                         "array_index": item["array_index"],
                         "abstract_type": item["abstract_type"]}
            response = self._game_commands().production_control(**arguments)
            # The engine applies Suspend/Abandon as a network event on a later
            # frame; wait for the observed state so the next call is not made
            # against a stale factory.
            deadline = time.monotonic() + 2.0
            while True:
                time.sleep(0.1)
                self.refresh_state(force=True)
                row = self._line_row(line)
                if action not in ("suspend", "resume") or bool(row["paused"]) == desired:
                    break
                if time.monotonic() >= deadline:
                    break
            changed = bool(response.changed)
            if action in ("suspend", "resume"):
                changed = bool(row["paused"]) == desired
            return {**row, "changed": changed}

    @_state_locked
    def ui_click_cell(self, *, x: int, y: int) -> dict[str, Any]:
        """Dispatch a ground click through the game UI handler at a map cell."""
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        if x > 32767 or y > 32767:
            raise ValueError("cell coordinates must fit a signed 16-bit CellStruct")
        return self._game_commands().ui_click_cell(x=x, y=y)

    @_state_locked
    def ui_sequence(self, operations: Sequence[dict[str, Any]]) -> dict[str, Any]:
        """Apply explicit state operations and clicks in one game-loop turn."""
        if not isinstance(operations, (list, tuple)):
            raise ValueError("operations must be a list")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        return self._game_commands().ui_sequence(operations=list(operations))

    @_state_locked
    def ui_set_mode(self, *, mode: str, on: bool) -> dict[str, Any]:
        """Apply one explicit UI mode through the game's own setter."""
        return self.ui_sequence([{"op": "set_mode", "mode": mode, "on": on}])

    @_state_locked
    def ui_beacon_place(self, cell: tuple[int, int]) -> dict[str, Any]:
        """Place one beacon through the game's own placement mode and click."""
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        self.refresh_state(force=True)
        self._require_in_game()
        for row in self._player_state.get("beacons") or ():
            if (row.get("cell_x"), row.get("cell_y")) == cell:
                raise ActionError(
                    "beacon_occupied",
                    f"a beacon already occupies cell {cell}; choose another cell",
                    retryable=True)
        return self.ui_sequence([
            {"op": "set_mode", "mode": "beacon", "on": True},
            {"op": "click", "cell": cell},
            {"op": "set_mode", "mode": "beacon", "on": False},
        ])

    @_state_locked
    def ui_beacon_select(self, cell: tuple[int, int]) -> dict[str, Any]:
        """Select a beacon by clicking it with no unit selection."""
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        self.ui_select()
        return self.ui_sequence([{"op": "click", "cell": cell}])

    @_state_locked
    def ui_beacon_delete(self) -> dict[str, Any]:
        """Delete the currently selected beacon through the game command."""
        return self.ui_command(name="Delete")

    @_state_locked
    def ui_path_loop(self, cell: tuple[int, int]) -> dict[str, Any]:
        """Close the planning path at an existing node cell."""
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        return self.ui_sequence([{"op": "path_loop", "cell": cell}])

    @_state_locked
    def ui_commands(self) -> list[str]:
        """List the game command names available to UiCommand."""
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        return self._game_commands().ui_command(name="").get("available", [])

    @_state_locked
    def ui_area_guard(self, *, cell: tuple[int, int]) -> dict[str, Any]:
        """Issue an area-guard click with Ctrl+Alt set for the click."""
        return self.ui_sequence([
            {"op": "set_modifiers", "ctrl": True, "alt": True},
            {"op": "click", "cell": cell},
        ])

    @_state_locked
    def ui_sidebar_cameos(self, *, tab: int | str,
                          all_pages: bool = False) -> list[str]:
        """List the cameos on a sidebar tab as "type:index".

        ``all_pages`` lists every build entry of the tab instead of only the
        page it is scrolled to, which is what a lookup by type needs.
        """
        tab = _tab_index(tab)
        self.refresh_state(force=True)
        self._require_in_game()
        return self._game_commands().ui_sidebar_cameo(
            tab=tab, item_type=-1, item_index=-1,
            all_pages=bool(all_pages)).get("available", [])

    @_state_locked
    def ui_sidebar_cameo(self, *, tab: int | str, item_type: int,
                         item_index: int, right_click: bool = False,
                         shift: bool = False) -> dict[str, Any]:
        """Click one sidebar cameo selected by AbstractType/ItemIndex."""
        tab = _tab_index(tab)
        for value, name in ((item_type, "item_type"), (item_index, "item_index")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        self.refresh_state(force=True)
        self._require_in_game()
        return self._game_commands().ui_sidebar_cameo(
            tab=tab, item_type=item_type, item_index=item_index,
            right_click=right_click, shift=shift)

    @_state_locked
    def ui_superweapon(self, *, index: int, cell: tuple[int, int],
                       target_id: int | None = None) -> dict[str, Any]:
        """Click a SuperWeaponType target; index is the 0..11 type enum."""
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise ValueError("index must be a nonnegative integer")
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        address = None if target_id is None else self._pool.resolve_address(target_id)
        return self._game_commands().ui_superweapon(
            index=index, cell=cell, object_address=address)

    @_state_locked
    def ui_place_building(self, *, type: str,
                          cell: tuple[int, int]) -> dict[str, Any]:
        """Start placement for a completed building and click its cell."""
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        item = self._resolve_type(type)
        if item["kind"] != "building":
            raise ValueError(f'"{item["type_id"]}" is not a building')
        factory = self._ready_factory(item)
        if factory is None:
            raise ActionError(
                "command_failed",
                f'no completed "{item["type_id"]}" is waiting to be placed',
                retryable=True)
        return self._game_commands().ui_place_building(
            object_address=factory.object, cell=cell)

    @_state_locked
    def ui_sidebar_tab(self, *, tab: int | str) -> dict[str, Any]:
        """Switch the sidebar's active tab through the game UI."""
        tab = _tab_index(tab)
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        return self._game_commands().ui_sidebar_tab(tab=tab)

    @_state_locked
    def ui_right_click(self) -> dict[str, Any]:
        """Dispatch a right-click through the game UI handler."""
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        return self._game_commands().ui_right_click()

    @_state_locked
    def ui_command(self, *, name: str, wwkey: int = 0) -> dict[str, Any]:
        """Execute a named game command through its normal UI path."""
        if not isinstance(name, str) or not name:
            raise ValueError("name must be a nonempty string")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        return self._game_commands().ui_command(name=name, wwkey=wwkey)

    @_state_locked
    def ui_select(self, *object_ids: int) -> dict[str, Any]:
        """Apply an exact selection set through the game UI primitives."""
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        addresses = [self._pool.resolve_address(object_id)
                     for object_id in object_ids]
        return self._game_commands().ui_select(object_addresses=addresses)

    @_state_locked
    def ui_click_object(self, *, object_id: int,
                        cell: tuple[int, int]) -> dict[str, Any]:
        """Dispatch a left-click on an observed object with an explicit cell."""
        if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id < 0:
            raise ValueError("object_id must be a nonnegative integer")
        if (not isinstance(cell, tuple) or len(cell) != 2 or
                any(isinstance(v, bool) or not isinstance(v, int) or v < 0
                    for v in cell)):
            raise ValueError("cell must be a nonnegative (x, y) tuple")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        address = self._pool.resolve_address(object_id)
        return self._game_commands().ui_click_object(
            object_address=address, cell=cell)

    @_state_locked
    def order_units_to_cell(self, *, unit_ids: Sequence[int] | None = None,
                            group: object = None, action: str,
                            x: int, y: int) -> dict[str, Any]:
        """Dispatch move or attack_move to a map cell; do not await arrival."""
        if action not in ("move", "attack_move", "attack_ground"):
            raise ValueError("action must be move, attack_move or attack_ground")
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        return self._order_units(unit_ids, action, group=group, cell=(x, y))

    @_state_locked
    def order_units_to_target(self, *, unit_ids: Sequence[int] | None = None,
                              group: object = None, action: str,
                              target_id: int) -> dict[str, Any]:
        """Dispatch an object-targeted order; the game decides its effect."""
        if action not in ("attack", "capture", "repair", "enter", "guard"):
            raise ValueError("action must be attack, capture, repair, enter or guard")
        if isinstance(target_id, bool) or not isinstance(target_id, int) or target_id < 0:
            raise ValueError("target_id must be a nonnegative integer")
        return self._order_units(unit_ids, action, group=group, target_id=target_id)

    @_state_locked
    def order_units(self, *, unit_ids: Sequence[int] | None = None,
                    group: object = None, action: str) -> dict[str, Any]:
        """Dispatch stop or deploy without a target; do not await completion."""
        if action not in ("stop", "deploy", "unload", "guard", "scatter"):
            raise ValueError(
                "action must be stop, deploy, unload, guard or scatter")
        return self._order_units(unit_ids, action, group=group)

    @_state_locked
    def _order_units(self, unit_ids: Sequence[int] | None, action: str, *,
                     group: object = None,
                     cell: tuple[int, int] | None = None,
                     target_id: int | None = None) -> dict[str, Any]:
        if (unit_ids is None) == (group is None):
            raise ValueError("provide exactly one of unit_ids or group")
        name = None if group is None else validate_group_name(group)
        ids = [] if unit_ids is None else _id_batch(unit_ids, "unit_ids", "unit")
        # Commands revalidate even in the same frame; cached historical rows
        # must never authorize an order or supply a hidden target's position.
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        skipped: list[dict[str, Any]] = []
        requested = len(ids)
        if name is None:
            # A batch survives individual losses: units that cannot take an order
            # now are reported and the rest still receive it.
            pointers, usable = [], []
            for object_id in ids:
                try:
                    pointers.append(
                        self._pool.resolve_address(object_id, kind="units", owned=True))
                except QueryValidationError:
                    skipped.append({"id": object_id,
                                    "state": self._pool.state(object_id),
                                    "reason": self._skip_reason(object_id)})
                    continue
                usable.append(object_id)
            if not usable:
                raise ActionError("no_usable_units", self._no_usable_units(skipped),
                                  retryable=True)
            ids = usable
        else:
            members = self._groups.members(name)
            requested = len(members)
            pointers, ids = [], []
            for member in members:
                try:
                    pointers.append(
                        self._pool.resolve_address(member, kind="units", owned=True))
                except QueryValidationError:
                    # Retained IDs survive transports and garrisons, so a member
                    # that cannot receive orders now stays in the group.
                    skipped.append({"id": member, "state": self._pool.state(member),
                                    "reason": self._skip_reason(member)})
                    continue
                ids.append(member)
            if not ids:
                raise ActionError(
                    "no_usable_units",
                    f"group '{name}' has no unit that can take an order now; "
                    f"check query_groups",
                    retryable=True)
        if target_id is not None:
            try:
                target = self._pool.resolve_address(target_id)
            except QueryValidationError as exc:
                raise ActionError(
                    "target_unavailable",
                    f"target {target_id} is not currently observed; query it again",
                    retryable=True) from exc
        else:
            target = None
        if cell is not None and not (cell[0] < self._map_size[0] and cell[1] < self._map_size[1]):
            raise ActionError("cell_unavailable", "destination cell is outside the map",
                              retryable=True)
        try:
            dispatched = self._game_commands().unit_order(
                pointers=pointers, action=action, target_pointer=target,
                cell=None if action == "enter" else cell, allow_partial=True)
        except RA2YRCppError as exc:
            raise ActionError("command_failed", str(exc), retryable=False) from exc
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        rejected = set(dispatched.get("rejected", ())) if dispatched else set()
        accepted: list[int] = []
        for object_id, pointer in zip(ids, pointers):
            if pointer in rejected:
                # The unit vanished between this seat's snapshot and the game
                # loop. Keep the reason generic: the snapshot cannot prove why.
                skipped.append({"id": object_id, "state": self._pool.state(object_id),
                                "reason": self._skip_reason(object_id)})
                continue
            accepted.append(object_id)
        if not accepted:
            raise ActionError("no_usable_units", self._no_usable_units(skipped),
                              retryable=True)
        receipt = {"action": action, "unit_ids": accepted, "submitted": True,
                   "requested": requested, "skipped": skipped}
        if name is not None:
            receipt["group"] = name
        return receipt

    def _skip_reason(self, object_id: int) -> str:
        """Explain why one unit of a batch cannot take the order."""
        state = self._pool.state(object_id)
        if state == "gone":
            return "destroyed"
        if state == "unobserved":
            return "out_of_sight"
        if self._pool.kind_of(object_id) != "units":
            return "not_a_unit"
        if self._pool.owner_of(object_id) != self._pool.player_id:
            return "not_owned"
        return "unavailable"

    def _no_usable_units(self, skipped: Sequence[dict[str, Any]]) -> str:
        details = ", ".join(f"{item['id']}: {item['reason']}" for item in skipped)
        return f"no unit in this batch can take an order now ({details})"

    @_state_locked
    def set_group(self, *, name: object, unit_ids: Sequence[int]) -> dict[str, Any]:
        """Name a set of local units so later orders can reference it by name."""
        ids = _id_batch(unit_ids, "unit_ids", "unit")
        key = validate_group_name(name)
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        for id in ids:
            self._pool.resolve_address(id, kind="units", owned=True)
        self._groups.set(key, ids)
        return {"group": key, "unit_ids": ids, "submitted": True}

    @_state_locked
    def group_unit_ids(self, name: object) -> list[int]:
        """Members of a session group, in the order they were saved."""
        return [int(member) for member in self._groups.members(name)]

    @_state_locked
    def query_groups(self) -> dict[str, Any]:
        """List session groups; each member reports whether it can take orders now."""
        self.refresh_state()
        groups = []
        for name, members in self._groups.items():
            rows = []
            for member in members:
                state = self._pool.state(member)
                rows.append({"id": member, "state": state})
            groups.append({"group": name, "count": len(members),
                           "active_count": sum(1 for row in rows if row["state"] == "active"),
                           "members": rows})
        return {"groups": groups}

    @_state_locked
    def clear_group(self, *, name: object) -> dict[str, Any]:
        """Forget a session group; member units keep their current orders."""
        key = validate_group_name(name)
        return {"group": key, "cleared": self._groups.clear(key)}

    @_state_locked
    def redeploy_building(self, *, building_id: int, x: int, y: int) -> dict[str, Any]:
        """Repack one deployed building and send it to a cell, as a click does."""
        if isinstance(building_id, bool) or not isinstance(building_id, int) or building_id < 0:
            raise ValueError("building_id must be a nonnegative integer")
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        if not (x < self._map_size[0] and y < self._map_size[1]):
            raise ValueError("destination cell is outside the map")
        pointer = self._pool.resolve_address(building_id, kind="buildings", owned=True)
        try:
            self._game_commands().unit_order(pointers=[pointer], action="redeploy",
                                             cell=(x, y))
        finally:
            # The repack is queued as a sell event; state may change either way.
            self._pool_ready = False
        return {"building_id": building_id, "cell": {"x": x, "y": y}, "submitted": True}

    @_state_locked
    def sell_buildings(self, *, building_ids: Sequence[int]) -> dict[str, Any]:
        """Dispatch one sell order; removal and refund are not awaited."""
        ids = _id_batch(building_ids, "building_ids", "building")
        # A cached row never authorizes a sale; resolve against a fresh snapshot.
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        pointers = [self._pool.resolve_address(id, kind="buildings", owned=True)
                    for id in ids]
        try:
            self._game_commands().unit_order(pointers=pointers, action="sell")
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"action": "sell", "building_ids": ids, "submitted": True}

    @_state_locked
    def set_building_repair(self, *, building_ids: Sequence[int],
                            on: bool) -> dict[str, Any]:
        """Set local buildings' repair state; healing and billing continue after it."""
        if not isinstance(on, bool):
            raise ValueError("on must be a boolean")
        ids = _id_batch(building_ids, "building_ids", "building")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        pointers = [self._pool.resolve_address(id, kind="buildings", owned=True)
                    for id in ids]
        try:
            self._game_commands().set_building_repair(pointers=pointers, on=on)
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"on": on, "building_ids": ids, "submitted": True}

    @_state_locked
    def set_primary_factory(self, *, building_id: int) -> dict[str, Any]:
        """Make one local building its line's primary factory; the engine picks the line."""
        if isinstance(building_id, bool) or not isinstance(building_id, int) or building_id < 0:
            raise ValueError("building_id must be a nonnegative integer")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        pointer = self._pool.resolve_address(building_id, kind="buildings", owned=True)
        # The engine's primary-factory event toggles. The UI capability only
        # applies to a non-primary factory, so an already-primary building must
        # not be toggled off: that leaves the line's factory pointer inconsistent
        # and a later Suspend/Resume can crash the engine.
        observed = self._objects.get(pointer)
        if observed is not None and bool(getattr(observed, "is_primary_factory", False)):
            return {"building_id": building_id, "submitted": True, "changed": False}
        try:
            self._game_commands().set_primary_factory(pointer=pointer)
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"building_id": building_id, "submitted": True, "changed": True}

    @_state_locked
    def set_rally_point(self, *, building_id: int, x: int, y: int) -> dict[str, Any]:
        """Move one factory's rally point; query_buildings exposes the applied cell as rally_point."""
        if isinstance(building_id, bool) or not isinstance(building_id, int) or building_id < 0:
            raise ValueError("building_id must be a nonnegative integer")
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        if not (x < self._map_size[0] and y < self._map_size[1]):
            raise ValueError("rally cell is outside the map")
        pointer = self._pool.resolve_address(building_id, kind="buildings", owned=True)
        try:
            self._game_commands().set_rally_point(pointer=pointer, cell=(x, y))
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"building_id": building_id, "cell": {"x": x, "y": y}, "submitted": True}

    @_state_locked
    def unload_building(self, *, building_id: int) -> dict[str, Any]:
        """Order one local building to release its garrison; nothing is awaited."""
        if isinstance(building_id, bool) or not isinstance(building_id, int) or building_id < 0:
            raise ValueError("building_id must be a nonnegative integer")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        pointer = self._pool.resolve_address(building_id, kind="buildings", owned=True)
        try:
            self._game_commands().unit_order(pointers=[pointer], action="unload")
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"building_id": building_id, "submitted": True}

    @_state_locked
    def launch_superweapon(self, *, superweapon: int, x: int,
                           y: int) -> dict[str, Any]:
        """Fire one ready superweapon at a map cell; the engine decides the effect."""
        if isinstance(superweapon, bool) or not isinstance(superweapon, int) \
                or not 0 <= superweapon <= 11:
            raise ValueError("superweapon must be a type index from 0 to 11")
        if superweapon in (3, 4):
            raise ValueError("use launch_chronosphere with source and target cells")
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        if not (x < self._map_size[0] and y < self._map_size[1]):
            raise ValueError("target cell is outside the map")
        entry = next((item for item in self._player_row().get("superweapons", ())
                      if item["type"] == superweapon), None)
        if entry is None:
            raise ValueError(f"the player does not hold superweapon {superweapon}")
        # Readiness may change after observation; the native command revalidates
        # the live state. Single-player acknowledges the native call, multiplayer
        # only acknowledges the queued event.
        try:
            dispatched = self._game_commands().launch_superweapon(
                superweapon=superweapon, cell=(x, y))
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"superweapon": superweapon, "cell": {"x": x, "y": y},
                "submitted": True, "dispatched": dispatched}

    @_state_locked
    def launch_chronosphere(self, *, source_x: int, source_y: int,
                           target_x: int, target_y: int) -> dict[str, Any]:
        """Dispatch both Chronosphere phases in one local game-loop command."""
        for name, value in (("source_x", source_x), ("source_y", source_y),
                            ("target_x", target_x), ("target_y", target_y)):
            if isinstance(value, bool) or not isinstance(value, int) \
                    or not 0 <= value <= 32767:
                raise ValueError(f"{name} must be a cell index from 0 to 32767")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        for label, x, y in (("source", source_x, source_y),
                            ("target", target_x, target_y)):
            if not (x < self._map_size[0] and y < self._map_size[1]):
                raise ValueError(f"{label} cell is outside the map")
        if not any(s["type"] == 3 for s in self._player_row().get("superweapons", ())):
            raise ValueError("the player does not hold a Chronosphere")
        try:
            stages = self._game_commands().launch_chronosphere(
                source=(source_x, source_y), destination=(target_x, target_y))
        finally:
            # Either stage may have executed even if its acknowledgement is lost.
            self._pool_ready = False
        return {"source": {"x": source_x, "y": source_y},
                "target": {"x": target_x, "y": target_y},
                "submitted": True, **stages}

    @_state_locked
    def _own_beacons(self) -> list[dict[str, Any]]:
        """Beacons the local player owns, as the last refresh observed them."""
        return [row for row in self._player_state.get("beacons") or ()
                if row.get("mine")]

    @_state_locked
    def _require_beacon_session(self) -> None:
        """Beacons only make sense where the engine broadcasts them."""
        if self._game_info.get("game_mode") not in MULTIPLAYER_MODES:
            raise ActionError(
                "not_multiplayer",
                "beacons are only shared in LAN or internet matches; "
                "campaign and skirmish have no other seat to show them",
                retryable=False)

    @_state_locked
    def _require_beacon_house(self) -> int:
        """The engine stores beacon rows for house indices 0..7 only."""
        house_id = self._player_row().get("house_id")
        if not isinstance(house_id, int) or not 0 <= house_id < BEACON_HOUSES:
            raise ActionError(
                "unsupported_house",
                f"house {house_id} has no beacon row; the engine keeps beacon "
                f"slots for house indices 0 to {BEACON_HOUSES - 1} only",
                retryable=False)
        return house_id

    @_state_locked
    def _resolve_beacon(self, slot: int | None, cell_x: int | None,
                        cell_y: int | None) -> dict[str, Any]:
        """Name one local beacon; the engine only addresses beacons by slot."""
        own = self._own_beacons()
        if slot is not None:
            match = next((row for row in own if row.get("slot") == slot), None)
            if match is None:
                raise ActionError(
                    "target_unavailable",
                    f"no beacon of the local player in slot {slot}",
                    retryable=True)
            return match
        if cell_x is not None:
            matches = [row for row in own
                       if row.get("cell_x") == cell_x and row.get("cell_y") == cell_y]
            if not matches:
                raise ActionError(
                    "target_unavailable",
                    f"no beacon of the local player on cell ({cell_x}, {cell_y})",
                    retryable=True)
            if len(matches) > 1:
                raise ValueError(
                    f"{len(matches)} local beacons share cell ({cell_x}, {cell_y}); "
                    "pass slot instead")
            return matches[0]
        if not own:
            raise ActionError("target_unavailable",
                              "the local player has no beacons", retryable=True)
        if len(own) > 1:
            raise ValueError(
                f"the local player has {len(own)} beacons; pass slot or cell")
        return own[0]

    @_state_locked
    def place_beacon(self, *, cell_x: int, cell_y: int) -> dict[str, Any]:
        """Place one beacon on a map cell and return the slot the engine filled."""
        for value, name in ((cell_x, "cell_x"), (cell_y, "cell_y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        # The engine only broadcasts beacons on the multiplayer path: elsewhere
        # the object stays local and nobody else can ever see it.
        self._require_beacon_session()
        self._require_beacon_house()
        for row in self._player_state.get("beacons") or ():
            if (row.get("cell_x"), row.get("cell_y")) == (cell_x, cell_y):
                raise ActionError(
                    "beacon_occupied",
                    f"a beacon already occupies cell ({cell_x}, {cell_y}); "
                    "choose another cell",
                    retryable=True)
        # Three slots per house; the native call refuses silently when full.
        if len(self._own_beacons()) >= BEACON_SLOTS:
            raise ActionError(
                "beacon_limit",
                f"the local player already holds {BEACON_SLOTS} beacons; "
                "remove one first",
                retryable=False)
        if not (cell_x < self._map_size[0] and cell_y < self._map_size[1]):
            raise ValueError("beacon cell is outside the map")
        try:
            receipt = self._game_commands().place_beacon(cell=(cell_x, cell_y))
        finally:
            # Dispatch may change state even when its acknowledgement is lost.
            self._pool_ready = False
        return {"slot": int(receipt["slot"]), "cell_x": cell_x, "cell_y": cell_y,
                "submitted": True}

    @_state_locked
    def remove_beacon(self, *, slot: int | None = None, cell_x: int | None = None,
                      cell_y: int | None = None) -> dict[str, Any]:
        """Remove one beacon of the local player and tell the other seats."""
        _validate_beacon_locator(slot, cell_x, cell_y)
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        self._require_beacon_session()
        self._require_beacon_house()
        target = self._resolve_beacon(slot, cell_x, cell_y)
        try:
            self._game_commands().remove_beacon(slot=target["slot"])
        finally:
            self._pool_ready = False
        return {"slot": target["slot"], "cell_x": target["cell_x"],
                "cell_y": target["cell_y"], "submitted": True}

    @_state_locked
    def set_beacon_text(self, *, text: str, slot: int | None = None,
                        cell_x: int | None = None,
                        cell_y: int | None = None) -> dict[str, Any]:
        """Replace one beacon's text; allies see it once the engine broadcasts."""
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        units = len(text.encode("utf-16-le")) // 2
        if units > BEACON_TEXT_LIMIT:
            raise ValueError(
                f"beacon text is {units} UTF-16 units; the engine keeps at most "
                f"{BEACON_TEXT_LIMIT}")
        if any(character in text for character in "\x00\r\n"):
            raise ValueError("beacon text cannot contain NUL, CR or LF")
        _validate_beacon_locator(slot, cell_x, cell_y)
        self.refresh_state(force=True)
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        self._require_in_game()
        self._require_beacon_session()
        self._require_beacon_house()
        target = self._resolve_beacon(slot, cell_x, cell_y)
        try:
            self._game_commands().set_beacon_text(slot=target["slot"], text=text)
        finally:
            self._pool_ready = False
        return {"slot": target["slot"], "cell_x": target["cell_x"],
                "cell_y": target["cell_y"], "text": text, "submitted": True}

    @_state_locked
    def _player_row(self) -> dict[str, Any]:
        for house in self._game_info.get("players", ()):
            if house.get("current_player"):
                return house
        return {}

    @_state_locked
    def get_map_render_snapshot(self, *, x: int = 0, y: int = 0,
                                width: int | None = None,
                                height: int | None = None,
                                cell_fields: Sequence[str] | None = None,
                                ) -> dict[str, Any]:
        """Copy one consistent in-game frame for the map renderer.

        The returned cells and objects are all from the same refresh.  Objects
        are limited to the current visible set; hidden or off-map objects never
        enter the result.  A caller that renders a large map can name a smaller
        rectangle instead of requesting every cell.
        """
        for value, name in ((x, "x"), (y, "y")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer cell index")
        for value, name in ((width, "width"), (height, "height")):
            if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int) or value < 1):
                raise ValueError(f"{name} must be a positive integer or null")
        self.refresh_state()
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        if self._map_data is None:
            raise QueryValidationError("map snapshot is not available yet")
        map_width, map_height = self._map_size
        if width is None:
            width = map_width - x
        if height is None:
            height = map_height - y
        if width < 1 or height < 1:
            raise ValueError("render bounds do not overlap the map")
        if x + width > map_width or y + height > map_height:
            raise ValueError("render bounds are outside the map")
        if width * height > 1_048_576:
            raise QueryValidationError(
                "map render bounds cover more than 1048576 cells")
        requested_fields = validate_map_fields(cell_fields)
        projected_fields = tuple(dict.fromkeys(
            ("land_type", "shrouded", "visible", *requested_fields)))

        def inside(cell_x: int, cell_y: int) -> bool:
            return x <= cell_x < x + width and y <= cell_y < y + height

        projected = project_map_cells(
            self._map_data, x=x, y=y, width=width, height=height,
            fields=projected_fields, overlay_types=self._overlay_types)

        objects: list[dict[str, Any]] = []

        def add_object(row: Mapping[str, Any], kind: str) -> None:
            position = row.get("position")
            if not isinstance(position, Mapping):
                return
            cell_x, cell_y = position.get("cell_x"), position.get("cell_y")
            if isinstance(cell_x, bool) or isinstance(cell_y, bool)                     or not isinstance(cell_x, int) or not isinstance(cell_y, int):
                return
            cells: list[list[int]] = []
            full_cells: list[list[int]] = []
            if kind == "building":
                address = None
                try:
                    address = self._pool.resolve_address(
                        int(row["id"]), kind="buildings")
                except Exception:  # noqa: BLE001 - a vanished id is not an object
                    address = None
                if address:
                    for cell in footprint_cells(self._map_data, address):
                        cx, cy = int(cell["x"]), int(cell["y"])
                        full_cells.append([cx, cy])
                        index = cy * map_width + cx
                        if (0 <= index < len(self._map_data.cells)
                                and not bool(self._map_data.cells[index].shrouded)
                                and inside(cx, cy)):
                            cells.append([cx, cy])
            if not cells:
                if not inside(cell_x, cell_y):
                    return
                cells = [[cell_x, cell_y]]
            if not cells:
                return
            if not full_cells:
                full_cells = list(cells)
            objects.append({
                "id": row.get("id"),
                "kind": kind,
                "type_name": row.get("type_name"),
                "owner_house_id": row.get("owner_house_id"),
                "is_mine": bool(row.get("is_mine", False)),
                "visible": True,
                "center": [cell_x, cell_y],
                "cells": cells,
                "full_cells": full_cells,
                "fields": dict(row),
            })

        for row in self._pool.rows("units", visible=True):
            add_object(row, "unit")
        for row in self._pool.rows("buildings", visible=True):
            add_object(row, "building")
        return {
            "frame": self._frame,
            "map": {"width": map_width, "height": map_height},
            "bounds": {"x": x, "y": y, "width": width, "height": height},
            "cells": projected["cells"],
            "objects": objects,
        }

    @_state_locked
    def get_map_cells(self, *, x: int, y: int, width: int = 1, height: int = 1,
                      fields: Sequence[str] | None = None) -> dict[str, Any]:
        """Read one map rectangle as the local player sees it now.

        Shrouded cells are terrain the player has not explored, so they carry
        only their coordinates and the shrouded flag.
        """
        x, y, width, height = validate_map_area(x, y, width, height)
        names = validate_map_fields(fields)
        self.refresh_state()
        if self._game_info["stage"] is not GameStage.IN_GAME:
            raise ActionError("not_in_game", "no active match", retryable=True)
        if self._map_data is None:
            raise QueryValidationError("map snapshot is not available yet")
        return {"frame": self._frame,
                **project_map_cells(self._map_data, x=x, y=y, width=width,
                                    height=height, fields=names,
                                    overlay_types=self._overlay_types)}

    @_state_locked
    def building_footprint(self, *, id: int) -> dict[str, Any]:
        """Cells the building occupies, from the engine's per-cell object lists."""
        self.refresh_state()
        self._require_in_game()
        address = self._pool.resolve_address(int(id), kind="buildings")
        if self._map_data is None:
            raise QueryValidationError("map snapshot is not available yet")
        row = next((item for item in self._pool.rows("buildings", visible=None)
                    if int(item.get("id", -1)) == int(id)), None)
        cells = footprint_cells(self._map_data, address)
        return {"frame": self._frame,
                "id": int(id),
                "type_id": (row or {}).get("type_id"),
                "type_name": (row or {}).get("type_name"),
                "cells": cells,
                "returned": len(cells)}

    @_state_locked
    def query_units(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Refresh if needed, then query unit dictionaries in the shared pool."""
        owner = normalize_owner(owner)
        validate_query(id, type_name, owner, visible, fields)
        self.refresh_state()
        return self._pool.query_units(id=id, type_name=type_name, owner=owner,
                                      visible=visible, fields=fields)

    @_state_locked
    def query_buildings(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Refresh if needed, then query building dictionaries including garrison."""
        owner = normalize_owner(owner)
        validate_query(id, type_name, owner, visible, fields, kind="buildings")
        self.refresh_state()
        return self._pool.query_buildings(id=id, type_name=type_name, owner=owner,
                                          visible=visible, fields=fields)

    def set_notice_sink(self, sink: Callable[[dict[str, Any]], None] | None) -> None:
        """Point notices at the host that delivers them; there is only one."""
        if sink is not None and not callable(sink):
            raise ValueError("notice sink must be callable")
        self._notice_sink = sink

    def subscribe_events(
        self, handler: Callable[[dict[str, Any]], None],
    ) -> Callable[[], None]:
        """Receive every game event; the returned call stops this registration.

        Handlers run on the receiver thread, so they must stay short. Removing a
        handler is idempotent and safe from inside a delivery.
        """
        if not callable(handler):
            raise ValueError("event handler must be callable")
        with self._event_lock:
            self._event_handlers.append(handler)

        removed = False
        def unsubscribe() -> None:
            nonlocal removed
            with self._event_lock:
                if removed:
                    return
                removed = True
                try:
                    self._event_handlers.remove(handler)
                except ValueError:
                    pass
        return unsubscribe

    def _deliver_event(self, envelope: dict[str, Any]) -> None:
        """Hand one game event to every Action that registered for it."""
        name = envelope.get("event") if isinstance(envelope, Mapping) else None
        if name in ("match_loading", "match_started", "match_ended"):
            self._reset_frame_clock({
                "match_loading": "new match loading",
                "match_started": "new match started",
                "match_ended": "match ended",
            }[name])
        with self._event_lock:
            handlers = tuple(self._event_handlers)
        for handler in handlers:
            try:
                handler(deepcopy(envelope))
            except Exception:
                LOG.exception("game event handler failed")

    def start_events(self) -> None:
        """Listen independently of tool calls; the receiver owns reconnection."""
        from ..engine.ra2yrcpp.events import EventStreamClient

        with self._event_lock:
            if self._closed or self._event_client is not None:
                return
            client = self._reader.client
            self._event_client = EventStreamClient(
                client.host, client.port, self._deliver_event)
            self._event_client.start()

    def close(self) -> None:
        """Stop the background receiver; never join it while holding its sink lock."""
        with self._event_lock:
            self._closed = True
            client, self._event_client = self._event_client, None
        with self._frame_lock:
            self._frame_lock.notify_all()
        if client is not None:
            client.close()

    def notify_agent(self, *, notice: str, data: dict[str, Any] | None = None,
                     urgent: bool = False, frame: int | None = None,
                     perception: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Ask the host to make the model aware of something a caller observed.

        This is a transport primitive, not a match watcher: it keeps no history,
        decides nothing about when something happened, and does not wake anyone
        by itself. An explicit frame preserves the source's frame; otherwise the
        last observed frame is used without a fresh probe. `urgent` is only the
        caller's preference; acting on it is the host's decision.
        """
        if not isinstance(notice, str) or not notice.strip():
            raise ValueError("notice must be a nonempty string")
        name = notice.strip()
        if len(name) > MAX_NOTICE_NAME:
            raise ValueError(f"notice must be at most {MAX_NOTICE_NAME} characters")
        if data is not None and not isinstance(data, dict):
            raise ValueError("data must be an object or null")
        if not isinstance(urgent, bool):
            raise ValueError("urgent must be a boolean")
        if frame is not None and (isinstance(frame, bool) or not isinstance(frame, int)
                                  or not 0 <= frame <= (1 << 64) - 1):
            raise ValueError("frame must be an unsigned 64-bit integer")
        if perception is not None and (
                not isinstance(perception, list) or
                any(not isinstance(item, dict) for item in perception)):
            raise ValueError("perception must be a list of objects")
        envelope = {"notice": name, "frame": int(self._frame) if frame is None else frame,
                    "data": deepcopy(data) if data is not None else None,
                    "urgent": urgent}
        if perception:
            envelope["perception"] = deepcopy(perception)
        try:
            json.dumps(envelope, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("data must be JSON serializable") from exc
        if self._notice_sink is not None:
            self._notice_sink(deepcopy(envelope))
        return envelope
