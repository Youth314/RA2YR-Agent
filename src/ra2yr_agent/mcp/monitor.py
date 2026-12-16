"""Single owner of per-seat game process state.

The monitor polls each registered seat's process manager on one background
thread and keeps the latest normalized status. Callers read the cache or
subscribe to transitions instead of querying the manager themselves, so a
process state has one source and one polling cadence.
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from collections.abc import Mapping
from typing import Any, Callable

from ra2yr_agent.runtime import GameProcessError

logger = logging.getLogger(__name__)

#: Manager status fields kept in the cache; ``message`` joins them on errors.
_STATUS_KEYS = ("state", "game", "directory", "port")

#: Cache bookkeeping that never leaves the monitor.
_INTERNAL_KEYS = frozenset({"since", "checked_at"})

#: Bounded wait for the poll thread when the monitor closes.
_CLOSE_TIMEOUT_S = 5.0


def _public(status: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in status.items() if key not in _INTERNAL_KEYS}


def _copy(status: Mapping[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(dict(status))


class SeatMonitor:
    """Poll every seat's manager and publish status transitions."""

    def __init__(self, registry: Any, *, interval_s: float = 1.0) -> None:
        self._registry = registry
        self._interval_s = max(0.01, float(interval_s))
        self._lock = threading.Lock()
        self._poll_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._closed = False
        # Seats are mutable dataclasses (and therefore unhashable); keep the
        # seat object beside its entry so its id cannot be reused while cached.
        self._cache: dict[int, tuple[Any, dict[str, Any]]] = {}
        self._listeners: list[Callable[[Any, dict | None, dict], None]] = []

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        """Start the poll thread once; the first poll runs before waiting."""
        with self._lock:
            if self._closed or self._thread is not None:
                return
            thread = threading.Thread(
                target=self._run, name="seat-monitor", daemon=True)
            self._thread = thread
            thread.start()

    def close(self) -> None:
        """Stop the poll thread; safe to call more than once."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            thread = self._thread
        self._stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=_CLOSE_TIMEOUT_S)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._poll_all()
            if self._stop.wait(self._interval_s):
                return

    # -- subscriptions -----------------------------------------------------

    def subscribe(self, callback: Callable[[Any, dict | None, dict], None]):
        """Call ``callback(seat, old, new)`` for later status transitions."""
        with self._lock:
            self._listeners.append(callback)

        def unsubscribe() -> None:
            with self._lock:
                try:
                    self._listeners.remove(callback)
                except ValueError:
                    pass

        return unsubscribe

    # -- polling -----------------------------------------------------------

    def _poll_all(self) -> None:
        try:
            seats = list(self._registry.seats())
        except Exception:  # noqa: BLE001 - a transient registry error must not end polling
            logger.exception("seat monitor could not list seats")
            return
        for seat in seats:
            if self._stop.is_set():
                return
            try:
                self._poll(seat)
            except Exception:  # noqa: BLE001 - one seat must not stop the others
                logger.exception("seat monitor could not poll seat %r",
                                 getattr(seat, "name", seat))

    @staticmethod
    def _normalize(status: Any) -> dict[str, Any]:
        if not isinstance(status, Mapping):
            return {"state": "error", "game": None,
                    "message": f"invalid process status: {type(status).__name__}"}
        normalized = {key: status[key] for key in _STATUS_KEYS if key in status}
        normalized.setdefault("state", "error")
        normalized.setdefault("game", None)
        if "message" in status:
            normalized["message"] = status["message"]
        return normalized

    def _poll(self, seat: Any) -> dict[str, Any]:
        """Query one manager and publish a transition when the status changed."""
        with self._poll_lock:
            try:
                raw = seat.manager.status()
            except Exception as error:  # noqa: BLE001 - unreadable is its own state
                normalized = {"state": "error", "game": None,
                              "message": f"{type(error).__name__}: {error}"}
            else:
                normalized = self._normalize(raw)
            now = time.monotonic()
            with self._lock:
                cached = self._cache.get(id(seat))
                old = cached[1] if cached is not None and cached[0] is seat else None
                old_public = _public(old) if old is not None else None
                changed = old_public != normalized
                if changed:
                    entry: dict[str, Any] = dict(normalized)
                    entry["since"] = now
                    entry["checked_at"] = now
                    self._cache[id(seat)] = (seat, entry)
                    listeners = list(self._listeners)
                else:
                    entry = old
                    entry["checked_at"] = now
                    listeners = []
                result = _copy(entry)
            new_public = _copy(normalized)
            old_copy = _copy(old_public) if old_public is not None else None
        if changed:
            for callback in listeners:
                try:
                    callback(seat, old_copy, new_public)
                except Exception:  # noqa: BLE001 - a subscriber must not kill polling
                    logger.exception("seat monitor listener failed for seat %r",
                                     getattr(seat, "name", seat))
        return result

    def refresh(self, seat: Any) -> dict[str, Any]:
        """Poll one seat now and return its cached status."""
        return self._poll(seat)

    def status(self, seat: Any) -> dict[str, Any]:
        """Return the cached status, polling once when the seat is unknown."""
        with self._lock:
            cached = self._cache.get(id(seat))
            if cached is not None and cached[0] is seat:
                return _copy(cached[1])
        return self.refresh(seat)

    def forget(self, seat: Any) -> None:
        """Drop a seat's cache entry, usually when its match retires."""
        with self._lock:
            cached = self._cache.get(id(seat))
            if cached is not None and cached[0] is seat:
                self._cache.pop(id(seat), None)

    # -- seat operations ---------------------------------------------------

    def start_seat(self, seat: Any) -> dict[str, Any]:
        """Start one seat's manager and cache the status it reports."""
        outcome = seat.manager.start()
        self.refresh(seat)
        return outcome

    def stop_seat(self, seat: Any, *, force: bool = False) -> dict[str, Any]:
        """Stop one seat's game, confirming the state through a fresh poll."""
        try:
            # Stopping is destructive: confirm the manager's current view
            # instead of acting on a cache that may be a poll interval old.
            status = self.refresh(seat)
            game = status.get("game")
            if game is None:
                state = status.get("state")
                if state == "stopped":
                    return {"state": "stopped"}
                return {"state": "running" if state == "running" else "error",
                        "message": "process status did not confirm that the instance stopped"}
            try:
                outcome = seat.manager.stop(game["game_id"], force=force)
            except GameProcessError:
                # A concurrent end-event status check may retire the game ID
                # after the snapshot above; accept only a fresh stopped status.
                status = self.refresh(seat)
                if status.get("state") == "stopped" and status.get("game") is None:
                    return {"state": "stopped"}
                raise
            self.refresh(seat)
            return outcome
        except Exception as error:  # noqa: BLE001 - report per seat, never abort
            return {"state": "error", "message": f"{type(error).__name__}: {error}"}
