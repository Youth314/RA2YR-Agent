"""Session-level event callbacks that run model-written workspace scripts.

A callback is a named workspace file plus the same event filters a
subscription accepts.  Matching events are queued per callback with
latest-wins semantics; a dispatcher starts one run per callback at a time and
never blocks the event stream.  The session's ``GamePythonRunner`` enforces
worker concurrency, cancellation and the run limit; this registry owns the
registration lifecycle and the observable status.
"""

from __future__ import annotations

import threading
import time
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

#: Default and hard upper bound for one callback run.
CALLBACK_TIMEOUT_S = 30.0
CALLBACK_MAX_TIMEOUT_S = 300.0

#: How many callbacks of one session may wait for a worker at once.
CALLBACK_PENDING_LIMIT = 8

#: Per-stream suffix retained in ``last`` for diagnosing a finished run.
CALLBACK_OUTPUT_TAIL_CHARS = 4096

#: Retry delay while all callback worker slots are busy.
_DISPATCH_WAIT_S = 0.1


class CallbackStartError(RuntimeError):
    """A callback run could not be started; the reason is shown in ``last``."""


@dataclass
class CallbackSpec:
    name: str
    file: str
    workspace: Path
    types: tuple[str, ...]
    where: dict[str, Any]
    cooldown_frames: int
    timeout_s: float
    last_frame: int | None = None
    pending: dict[str, Any] | None = None
    pending_frame: int | None = None
    pending_epoch: int = 0
    running: bool = False
    starting: bool = False
    run_id: str | None = None
    last: dict[str, Any] | None = None
    dropped: int = 0
    replaced: int = 0

    def config(self) -> dict[str, Any]:
        return {"name": self.name, "file": self.file,
                "types": list(self.types), "where": deepcopy(self.where),
                "cooldown_frames": self.cooldown_frames,
                "timeout_s": self.timeout_s,
                "workspace": str(self.workspace)}

    def status(self) -> dict[str, Any]:
        return {**self.config(),
                "running": self.running,
                "pending": self.pending is not None,
                "run_id": self.run_id,
                "dropped": self.dropped,
                "replaced": self.replaced,
                "last": deepcopy(self.last)}


@dataclass
class _Session:
    callbacks: dict[str, CallbackSpec] = field(default_factory=dict)
    dispatcher: threading.Thread | None = None
    #: Bumped when queued events are dropped, invalidating a picked event.
    epoch: int = 0
    #: Serializes starting a callback run with clearing pending events.
    dispatch_lock: threading.Lock = field(default_factory=threading.Lock)


def _event_name(event: Mapping[str, Any]) -> str | None:
    name = event.get("event")
    return name if isinstance(name, str) and name else None


def _event_frame(event: Mapping[str, Any]) -> int | None:
    frame = event.get("frame")
    if isinstance(frame, bool) or not isinstance(frame, int):
        return None
    return frame


def _callback_event(event: Mapping[str, Any], name: str) -> dict[str, Any]:
    data = event.get("data")
    return {"event": name, "frame": _event_frame(event),
            "data": deepcopy(dict(data)) if isinstance(data, Mapping) else {},
            "interrupt": bool(event.get("interrupt"))}


class CallbackRegistry:
    """Own callback registrations and dispatch matching events to workers."""

    def __init__(self, start_run: Callable[..., str], *,
                 pending_limit: int = CALLBACK_PENDING_LIMIT) -> None:
        if isinstance(pending_limit, bool) or not isinstance(pending_limit, int) \
                or pending_limit < 1:
            raise ValueError("pending_limit must be a positive integer")
        self._start_run = start_run
        self._pending_limit = int(pending_limit)
        self._lock = threading.RLock()
        self._condition = threading.Condition(self._lock)
        self._sessions: dict[str, _Session] = {}
        self._closed = False

    # -- registration ------------------------------------------------------

    def register(self, client: str, *, name: Any, file: Any, workspace: Path,
                 types: Any = None, where: Any = None,
                 cooldown_frames: Any = 0, timeout_s: Any = None) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise ValueError("callback name must be a nonempty string")
        if not isinstance(file, str) or not file:
            raise ValueError("callback file must be a nonempty string")
        if isinstance(cooldown_frames, bool) or not isinstance(cooldown_frames, int) \
                or cooldown_frames < 0:
            raise ValueError("cooldown_frames must be a nonnegative integer")
        if types is not None:
            if not isinstance(types, (list, tuple)) or any(
                    not isinstance(item, str) or not item for item in types):
                raise ValueError("types must be a list of event names")
            types = tuple(types)
        else:
            types = ()
        if where is not None and not isinstance(where, Mapping):
            raise ValueError("where must be an object")
        timeout = CALLBACK_TIMEOUT_S if timeout_s is None else timeout_s
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
                or not (timeout > 0) or timeout != timeout:
            raise ValueError("timeout_s must be a positive number")
        effective_timeout = min(float(timeout), CALLBACK_MAX_TIMEOUT_S)
        workspace_path = Path(workspace)
        root = workspace_path.resolve()
        path = (root / file).resolve()
        if path != root and root not in path.parents:
            raise ValueError("callback file must stay inside the workspace")
        if not path.is_file():
            raise ValueError(f"callback file does not exist: {file}")
        spec = CallbackSpec(
            name=name, file=str(path.relative_to(root)),
            workspace=workspace_path,
            types=types, where=dict(where or {}),
            cooldown_frames=int(cooldown_frames), timeout_s=effective_timeout)
        with self._lock:
            if self._closed:
                raise RuntimeError("callback registry is closed")
            session = self._sessions.setdefault(client, _Session())
            session.callbacks[name] = spec
        return spec.config()

    def unregister(self, client: str, name: Any) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise ValueError("callback name must be a nonempty string")
        with self._lock:
            session = self._sessions.get(client)
            removed = session.callbacks.pop(name, None) if session else None
        return {"name": name, "removed": removed is not None}

    def list(self, client: str) -> list[dict[str, Any]]:
        with self._lock:
            session = self._sessions.get(client)
            if session is None:
                return []
            return [spec.status() for spec in session.callbacks.values()]

    def last(self, client: str, name: Any = None) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(client)
            if name is not None:
                if not isinstance(name, str) or not name:
                    raise ValueError("callback name must be a nonempty string")
                spec = session.callbacks.get(name) if session else None
                if spec is None:
                    return {"name": name, "found": False, "last": None,
                            "running": False, "pending": False,
                            "dropped": 0, "replaced": 0}
                return {"name": name, "found": True,
                        "last": deepcopy(spec.last),
                        "running": spec.running,
                        "pending": spec.pending is not None,
                        "run_id": spec.run_id,
                        "dropped": spec.dropped,
                        "replaced": spec.replaced}
            rows = [] if session is None else [
                spec.status() for spec in session.callbacks.values()]
            return {"callbacks": rows}

    # -- matching and dispatch --------------------------------------------

    def handle(self, client: str, event: Mapping[str, Any]) -> None:
        """Queue matching callbacks; never blocks the event stream."""
        if not isinstance(event, Mapping):
            return
        name = _event_name(event)
        if name is None:
            return
        data = event.get("data")
        payload = data if isinstance(data, Mapping) else {}
        frame = _event_frame(event)
        with self._lock:
            if self._closed:
                return
            session = self._sessions.get(client)
            if session is None or not session.callbacks:
                return
            pending_total = sum(1 for spec in session.callbacks.values()
                                if spec.pending is not None)
            changed = False
            for spec in list(session.callbacks.values()):
                if spec.types and name not in spec.types:
                    continue
                if spec.where and any(payload.get(key) != value
                                      for key, value in spec.where.items()):
                    continue
                if (spec.cooldown_frames and frame is not None and
                        spec.last_frame is not None and
                        frame - spec.last_frame < spec.cooldown_frames):
                    continue
                spec.last_frame = frame
                queued = _callback_event(event, name)
                if spec.pending is not None:
                    spec.pending = queued
                    spec.pending_frame = frame
                    spec.pending_epoch = session.epoch
                    spec.replaced += 1
                    changed = True
                    continue
                if pending_total >= self._pending_limit:
                    spec.dropped += 1
                    continue
                spec.pending = queued
                spec.pending_frame = frame
                spec.pending_epoch = session.epoch
                pending_total += 1
                changed = True
            if changed:
                self._ensure_dispatcher_locked(client, session)

    def run_finished(self, client: str, name: str, run_id: str | None,
                     status: str, exception: Any = None, *,
                     stdout_tail: str = "", stderr_tail: str = "",
                     duration_ms: float | None = None) -> None:
        """Record one finished run and let a pending event start next."""
        with self._lock:
            session = self._sessions.get(client)
            if session is None:
                return
            spec = session.callbacks.get(name)
            if spec is None:
                return
            if not spec.starting and spec.run_id != run_id:
                return
            spec.running = False
            spec.starting = False
            spec.run_id = None
            previous = spec.last or {}
            def tail(value: Any) -> str:
                text = value if isinstance(value, str) else ""
                return text[-CALLBACK_OUTPUT_TAIL_CHARS:]
            elapsed = None
            if (isinstance(duration_ms, (int, float))
                    and not isinstance(duration_ms, bool)):
                elapsed = max(0.0, float(duration_ms))
            spec.last = {
                "event": previous.get("event"),
                "frame": previous.get("frame"),
                "run_id": run_id,
                "status": status,
                "exception": deepcopy(exception),
                "started_at": previous.get("started_at"),
                "ended_at": time.time(),
                "duration_ms": elapsed,
                "stdout_tail": tail(stdout_tail),
                "stderr_tail": tail(stderr_tail),
            }
            self._ensure_dispatcher_locked(client, session)

    def clear_pending(self, client: str, *, reason: str = "") -> int:
        """Drop queued events for a session; registrations and runs stay."""
        with self._lock:
            session = self._sessions.get(client)
        if session is None:
            return 0
        # Wait for a start that was already picked, so the event cannot run
        # against the seat that is being replaced or stopped.
        with session.dispatch_lock:
            with self._lock:
                if self._sessions.get(client) is not session:
                    return 0
                session.epoch += 1
                dropped = 0
                for spec in session.callbacks.values():
                    if spec.pending is not None:
                        spec.pending = None
                        spec.pending_frame = None
                        dropped += 1
                self._condition.notify_all()
                return dropped

    def clear(self, client: str) -> None:
        with self._lock:
            self._sessions.pop(client, None)
            self._condition.notify_all()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._condition.notify_all()

    def _ensure_dispatcher_locked(self, client: str,
                                  session: _Session) -> None:
        thread = session.dispatcher
        if thread is not None and thread.is_alive():
            self._condition.notify_all()
            return
        thread = threading.Thread(target=self._dispatch, args=(client,),
                                  daemon=True,
                                  name=f"game-callbacks-{client}")
        session.dispatcher = thread
        thread.start()

    def _dispatch(self, client: str) -> None:
        while True:
            with self._lock:
                if self._closed:
                    return
                session = self._sessions.get(client)
                if session is None:
                    return
                choice = next(
                    (spec for spec in session.callbacks.values()
                     if spec.pending is not None and not spec.running), None)
                if choice is None:
                    session.dispatcher = None
                    return
                event = choice.pending
                assert event is not None
                epoch = choice.pending_epoch
                choice.pending = None
                choice.pending_frame = None
                choice.running = True
                choice.starting = True
                choice.last = {
                    "event": event.get("event"),
                    "frame": event.get("frame"),
                    "run_id": None,
                    "status": "running",
                    "exception": None,
                    "started_at": time.time(),
                    "ended_at": None,
                }
                args = (client, choice.name, choice.file, choice.workspace,
                        event, choice.timeout_s)
            # Starting a run is serialized with clear_pending, so a seat
            # change cannot start an old event on a new binding.
            with session.dispatch_lock:
                with self._lock:
                    current = self._sessions.get(client)
                    if (current is not session or session.epoch != epoch
                            or args[1] not in session.callbacks):
                        stale = (session.callbacks.get(args[1])
                                 if session is not None else None)
                        if stale is not None:
                            stale.running = False
                            stale.starting = False
                            stale.run_id = None
                            stale.last = {
                                "event": event.get("event"),
                                "frame": event.get("frame"),
                                "run_id": None,
                                "status": "cancelled",
                                "exception": {
                                    "type": "Cancelled",
                                    "message": "queued event was dropped before it started",
                                },
                                "started_at": (stale.last or {}).get("started_at"),
                                "ended_at": time.time(),
                            }
                        continue
                try:
                    run_id = self._start_run(*args)
                except Exception as error:  # noqa: BLE001 - reported in `last`
                    from ra2yr_agent.mcp.game_python import RunLimitError
                    retry = isinstance(error, RunLimitError)
                    with self._lock:
                        current = self._sessions.get(client)
                        spec = (current.callbacks.get(args[1])
                                if current is not None else None)
                        if spec is not None:
                            spec.running = False
                            spec.starting = False
                            spec.run_id = None
                            if retry:
                                if spec.pending is None:
                                    spec.pending = event
                                    spec.pending_frame = event.get("frame")
                                    spec.pending_epoch = session.epoch
                                self._condition.wait(_DISPATCH_WAIT_S)
                            else:
                                spec.last = {
                                    "event": event.get("event"),
                                    "frame": event.get("frame"),
                                    "run_id": None,
                                    "status": "error",
                                    "exception": {"type": type(error).__name__,
                                                  "message": str(error)},
                                    "started_at": (spec.last or {}).get("started_at"),
                                    "ended_at": time.time(),
                                }
                    continue
                with self._lock:
                    current = self._sessions.get(client)
                    spec = (current.callbacks.get(args[1])
                            if current is not None else None)
                    if spec is None:
                        continue
                    spec.starting = False
                    if spec.running:
                        spec.run_id = run_id
                        if spec.last is not None:
                            spec.last["run_id"] = run_id
                    # If the run already finished, run_finished recorded it and
                    # this start call has nothing left to publish.
