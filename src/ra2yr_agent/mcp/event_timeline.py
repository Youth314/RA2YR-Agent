"""Per-binding raw game event timelines in the session workspace.

Each successful seat binding owns one append-only JSONL file under
``<workspace>/events``.  A writer thread keeps file I/O off the game event
receiver.  Capture boundaries follow binding changes, not match boundaries: a
capture may contain several game matches, and event-stream reconnects stay in
the same capture.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import secrets
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG = logging.getLogger(__name__)

SCHEMA_VERSION = 1
EVENTS_DIRECTORY = "events"

#: The default bounds one capture's JSONL file; a larger event timeline stops
#: recording and writes an explicit marker instead of growing without bound.
DEFAULT_MAX_BYTES = 64 * 1024 * 1024
#: Events queued for the writer thread; full queues are counted as dropped.
DEFAULT_QUEUE_SIZE = 1024


def default_max_bytes() -> int:
    """Per-capture file budget, overridable before the manager is created."""
    raw = os.environ.get("RA2YR_EVENT_TIMELINE_MAX_BYTES")
    if raw is not None:
        try:
            value = int(raw)
        except ValueError:
            LOG.warning("ignoring invalid RA2YR_EVENT_TIMELINE_MAX_BYTES=%r", raw)
        else:
            if value > 0:
                return value
            LOG.warning("ignoring nonpositive RA2YR_EVENT_TIMELINE_MAX_BYTES=%r", raw)
    return DEFAULT_MAX_BYTES


def _wall_time() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _encode(record: Mapping[str, Any]) -> bytes:
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


def _capture_id(now: datetime) -> str:
    stamp = now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"cap-{stamp}-{secrets.token_hex(3)}"


def _json_value(value: Any) -> Any:
    """Keep identity metadata JSON-safe without changing its meaning."""
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def _events_directory(workspace: Path) -> Path:
    if not workspace.is_absolute() or not workspace.is_dir():
        raise OSError(f"workspace is not an existing absolute directory: {workspace}")
    target = workspace / EVENTS_DIRECTORY
    if target.is_symlink():
        raise OSError(f"event timeline directory must not be a symlink: {target}")
    target.mkdir(mode=0o700, exist_ok=True)
    if target.is_symlink() or not target.is_dir():
        raise OSError(f"event timeline path is not a directory: {target}")
    return target


@dataclass(slots=True)
class _Capture:
    capture_id: str
    path: Path
    seat: Any
    host_match_id: str
    max_bytes: int
    header: bytes
    lock: threading.Lock = field(default_factory=threading.Lock)
    next_seq: int = 1
    closed: bool = False
    truncated: bool = False
    failed: bool = False
    dropped: int = 0
    events: int = 0
    written_bytes: int = 0
    stream: Any | None = None


@dataclass(frozen=True, slots=True)
class _OpenOp:
    capture: _Capture


@dataclass(frozen=True, slots=True)
class _EventOp:
    capture: _Capture
    seq: int
    line: bytes


@dataclass(frozen=True, slots=True)
class _EndOp:
    capture: _Capture
    seq: int
    reason: str
    wall_time: str
    mono_ns: int


class EventTimelineManager:
    """Own active captures and serialize their file writes."""

    def __init__(self, *, max_bytes: int | None = None,
                 queue_size: int = DEFAULT_QUEUE_SIZE) -> None:
        if max_bytes is None:
            max_bytes = default_max_bytes()
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) \
                or max_bytes < 1:
            raise ValueError("max_bytes must be a positive integer")
        if isinstance(queue_size, bool) or not isinstance(queue_size, int) \
                or queue_size < 1:
            raise ValueError("queue_size must be a positive integer")
        self._max_bytes = max_bytes
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=queue_size)
        self._lock = threading.RLock()
        self._idle = threading.Condition(self._lock)
        self._pending = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._closed = False
        self._by_client: dict[str, _Capture] = {}
        self._by_seat: dict[int, _Capture] = {}

    # -- capture lifecycle -------------------------------------------------

    def start_capture(self, *, workspace: Path | None, seat: Any, client: str,
                      match_id: str) -> str | None:
        """Start a capture for one binding; returns its id when file setup works."""
        if workspace is None:
            return None
        try:
            directory = _events_directory(Path(workspace))
        except OSError as error:
            LOG.warning("event timeline unavailable: %s", error)
            return None

        now = datetime.now(timezone.utc)
        seat_index = _json_value(getattr(seat, "index", None))
        seat_id = _json_value(getattr(getattr(seat, "manager", None), "seat_id", None))
        seat_name = _json_value(getattr(seat, "name", None))
        capture_id = _capture_id(now)
        path = directory / f"{capture_id}.jsonl"
        for _ in range(4):
            if not path.exists():
                break
            capture_id = _capture_id(now)
            path = directory / f"{capture_id}.jsonl"
        else:
            LOG.warning("event timeline could not allocate a unique capture file")
            return None

        try:
            header = _encode({
                "schema_version": SCHEMA_VERSION,
                "kind": "capture",
                "capture_id": capture_id,
                "started_at": _wall_time(),
                "started_mono_ns": time.monotonic_ns(),
                "seat_index": seat_index,
                "seat_id": seat_id,
                "seat_name": seat_name,
                "session_id": client,
                "host_match_id": match_id,
                "process_id": os.getpid(),
                "max_bytes": self._max_bytes,
            })
        except (TypeError, ValueError):
            LOG.warning("event timeline header could not be encoded")
            return None

        capture = _Capture(capture_id=capture_id, path=path, seat=seat,
                           host_match_id=match_id, max_bytes=self._max_bytes,
                           header=header)
        stale: list[_Capture] = []
        submitted = False
        with self._lock:
            if self._closed:
                return None
            old = self._by_client.get(client)
            if old is not None:
                stale.append(old)
            old = self._by_seat.get(id(seat))
            if old is not None and old not in stale:
                stale.append(old)
            for old in stale:
                self._unmap_locked(old)
            submitted = self._submit(_OpenOp(capture))
            if submitted:
                self._by_client[client] = capture
                self._by_seat[id(seat)] = capture
        for old in stale:
            self._end_capture(old, "rebound")
        return capture_id if submitted else None

    def record(self, seat: Any, envelope: Mapping[str, Any]) -> bool:
        """Offer one raw game event to the capture currently owning ``seat``."""
        if not isinstance(envelope, Mapping):
            return False
        with self._lock:
            capture = self._by_seat.get(id(seat))
        if capture is None or capture.seat is not seat:
            return False
        return self._record_capture(capture, envelope)

    def end_client(self, client: str, reason: str) -> int:
        with self._lock:
            capture = self._by_client.get(client)
            if capture is not None:
                self._unmap_locked(capture)
        if capture is None:
            return 0
        self._end_capture(capture, reason)
        return 1

    def end_seat(self, seat: Any, reason: str) -> int:
        with self._lock:
            capture = self._by_seat.get(id(seat))
            if capture is not None and capture.seat is not seat:
                capture = None
            if capture is not None:
                self._unmap_locked(capture)
        if capture is None:
            return 0
        self._end_capture(capture, reason)
        return 1

    def end_match(self, match_id: str, reason: str) -> int:
        with self._lock:
            captures = [capture for capture in self._active_locked()
                        if capture.capture_id and self._match_of(capture) == match_id]
            for capture in captures:
                self._unmap_locked(capture)
        for capture in captures:
            self._end_capture(capture, reason)
        return len(captures)

    def flush(self, timeout: float = 2.0) -> bool:
        """Wait for already queued writes; returns False when the deadline expires."""
        with self._idle:
            return self._idle.wait_for(lambda: self._pending == 0, timeout=timeout)

    def close(self, reason: str = "server_closed", *, timeout: float = 2.0) -> None:
        """End active captures, flush queued writes and stop the writer thread."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            captures = self._active_locked()
            self._by_client.clear()
            self._by_seat.clear()
            thread = self._thread
        for capture in captures:
            self._end_capture(capture, reason)
        self.flush(timeout)
        self._stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    # -- capture internals -------------------------------------------------

    @staticmethod
    def _match_of(capture: _Capture) -> str:
        return capture.host_match_id

    def _active_locked(self) -> list[_Capture]:
        seen: dict[str, _Capture] = {}
        for capture in (*self._by_client.values(), *self._by_seat.values()):
            seen[capture.capture_id] = capture
        return list(seen.values())

    def _unmap_locked(self, capture: _Capture) -> None:
        for client, current in list(self._by_client.items()):
            if current is capture:
                self._by_client.pop(client, None)
        for key, current in list(self._by_seat.items()):
            if current is capture:
                self._by_seat.pop(key, None)

    def _record_capture(self, capture: _Capture,
                        envelope: Mapping[str, Any]) -> bool:
        wall_time = _wall_time()
        mono_ns = time.monotonic_ns()
        with capture.lock:
            if capture.closed:
                return False
            if capture.truncated or capture.failed:
                capture.dropped += 1
                return False
            seq = capture.next_seq
            try:
                line = _encode({
                    "schema_version": SCHEMA_VERSION,
                    "kind": "event",
                    "capture_id": capture.capture_id,
                    "seq": seq,
                    "wall_time": wall_time,
                    "mono_ns": mono_ns,
                    "payload": dict(envelope),
                })
            except (TypeError, ValueError):
                capture.dropped += 1
                return False
            if not self._submit(_EventOp(capture, seq, line)):
                capture.dropped += 1
                return False
            capture.next_seq = seq + 1
            return True

    def _end_capture(self, capture: _Capture, reason: str) -> None:
        with capture.lock:
            if capture.closed:
                return
            capture.closed = True
            seq = capture.next_seq
            if self._submit(_EndOp(capture, seq, reason, _wall_time(),
                                   time.monotonic_ns())):
                capture.next_seq = seq + 1

    def _submit(self, operation: Any) -> bool:
        with self._lock:
            if self._stop.is_set():
                return False
            if self._thread is None or not self._thread.is_alive():
                thread = threading.Thread(target=self._run,
                                          name="ra2yr-event-timeline", daemon=True)
                self._thread = thread
                thread.start()
            try:
                self._queue.put_nowait(operation)
            except queue.Full:
                return False
            self._pending += 1
            return True

    # -- writer thread -----------------------------------------------------

    def _run(self) -> None:
        while True:
            try:
                operation = self._queue.get(timeout=0.05)
            except queue.Empty:
                if self._stop.is_set():
                    return
                continue
            try:
                if isinstance(operation, _OpenOp):
                    self._apply_open(operation.capture)
                elif isinstance(operation, _EventOp):
                    self._apply_event(operation.capture, operation.seq,
                                      operation.line)
                elif isinstance(operation, _EndOp):
                    self._apply_end(operation)
                else:
                    LOG.warning("event timeline ignored unknown queued operation")
            except Exception:  # noqa: BLE001 - a write failure must not kill the receiver
                LOG.exception("event timeline writer operation failed")
            finally:
                self._queue.task_done()
                with self._idle:
                    self._pending -= 1
                    if self._pending <= 0:
                        self._idle.notify_all()

    def _fail(self, capture: _Capture, error: BaseException | None = None) -> None:
        stream = None
        with capture.lock:
            if not capture.failed:
                capture.failed = True
                stream, capture.stream = capture.stream, None
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
        if error is not None:
            LOG.warning("event timeline %s failed: %s", capture.capture_id, error)

    def _apply_open(self, capture: _Capture) -> None:
        try:
            stream = capture.path.open("xb")
        except OSError as error:
            self._fail(capture, error)
            return
        try:
            stream.write(capture.header)
            stream.flush()
        except OSError as error:
            try:
                stream.close()
            except OSError:
                pass
            self._fail(capture, error)
            return
        with capture.lock:
            capture.stream = stream
            capture.written_bytes = len(capture.header)

    def _apply_event(self, capture: _Capture, seq: int, line: bytes) -> None:
        with capture.lock:
            stream = capture.stream
            failed = capture.failed
            truncated = capture.truncated
            size = capture.written_bytes
        if stream is None or failed:
            with capture.lock:
                capture.dropped += 1
            return
        if truncated:
            with capture.lock:
                capture.dropped += 1
            return
        if size + len(line) > capture.max_bytes:
            marker = _encode({
                "schema_version": SCHEMA_VERSION,
                "kind": "control",
                "capture_id": capture.capture_id,
                "seq": seq,
                "wall_time": _wall_time(),
                "mono_ns": time.monotonic_ns(),
                "control": "timeline_truncated",
                "reason": "max_bytes",
                "max_bytes": capture.max_bytes,
            })
            with capture.lock:
                capture.truncated = True
                capture.dropped += 1
            try:
                stream.write(marker)
                stream.flush()
            except OSError as error:
                self._fail(capture, error)
                return
            with capture.lock:
                capture.written_bytes += len(marker)
            return
        try:
            stream.write(line)
            stream.flush()
        except OSError as error:
            with capture.lock:
                capture.dropped += 1
            self._fail(capture, error)
            return
        with capture.lock:
            capture.written_bytes += len(line)
            capture.events += 1

    def _apply_end(self, operation: _EndOp) -> None:
        capture = operation.capture
        with capture.lock:
            stream = capture.stream
            capture.stream = None
            failed = capture.failed
            truncated = capture.truncated
            dropped = capture.dropped
            events = capture.events
        if stream is None:
            return
        if not failed:
            footer = _encode({
                "schema_version": SCHEMA_VERSION,
                "kind": "capture_end",
                "capture_id": capture.capture_id,
                "seq": operation.seq,
                "wall_time": operation.wall_time,
                "mono_ns": operation.mono_ns,
                "reason": operation.reason,
                "complete": not truncated and dropped == 0 and not failed,
                "events": events,
                "dropped": dropped,
                "truncated": truncated,
            })
            try:
                stream.write(footer)
                stream.flush()
            except OSError as error:
                self._fail(capture, error)
        try:
            stream.close()
        except OSError:
            pass
