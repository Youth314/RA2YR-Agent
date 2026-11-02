"""Bounded, best-effort command evidence. Never writes to MCP stdout."""
from __future__ import annotations

import atexit
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from queue import Queue, Full, Empty
import re
import sys
from threading import Thread, Lock
import time
from typing import Any
import uuid

from .paths import AgentHome, StorageError, validate_application_write

_TOKEN = re.compile(r"[A-Za-z0-9_.-]{1,96}\Z")
_TRACE: ContextVar[str | None] = ContextVar("ra2yr_trace", default=None)
_RUN = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12]
_INSTANCE = uuid.uuid4().hex
_FIELDS = frozenset({"command", "command_id", "queue_id", "frame", "result", "error_code",
                     "duration_ms", "completion_unknown", "exit_code", "signal", "count",
                     "dropped", "port", "request_id", "read_only", "cpu", "mask"})


def token(value: Any, fallback: str = "unknown") -> str:
    return value if (isinstance(value, str) and value not in {".", ".."}
                     and _TOKEN.fullmatch(value)) else fallback


def current_trace() -> str:
    return _TRACE.get() or uuid.uuid4().hex


@contextmanager
def trace_context(trace_id: Any = None):
    value = token(trace_id, "") or _TRACE.get() or uuid.uuid4().hex
    reset = _TRACE.set(value)
    try:
        yield value
    finally:
        _TRACE.reset(reset)


@dataclass(frozen=True)
class LogLimits:
    max_bytes: int = 8 * 1024 * 1024
    files: int = 4
    queue_size: int = 1024
    total_bytes: int = 512 * 1024 * 1024

    @classmethod
    def from_env(cls) -> LogLimits:
        names = {"max_bytes": "RA2YR_LOG_MAX_BYTES", "files": "RA2YR_LOG_FILES",
                 "queue_size": "RA2YR_LOG_QUEUE_SIZE", "total_bytes": "RA2YR_LOG_TOTAL_BYTES"}
        values = {field: int(os.environ[name]) for field, name in names.items() if name in os.environ}
        return cls(**values)

    def __post_init__(self):
        for value in (self.max_bytes, self.files, self.queue_size, self.total_bytes):
            if type(value) is not int or value <= 0:
                raise ValueError("log limits must be positive integers")
        if self.files > 32 or self.queue_size > 65536 or self.max_bytes > self.total_bytes:
            raise ValueError("log limits exceed supported bounds")


class JsonlWriter:
    """One stream appends only to its own files; no cross-process coordination.

    Multiple processes therefore never block each other. The global quota is a
    soft check read once when the stream opens and after each rotation.
    """
    def __init__(self, home: AgentHome, run_id: str, seat: str, instance: str,
                 component: str, limits: LogLimits):
        self.home, self.limits = home, limits
        self.parts = tuple(token(x, "") for x in (run_id, seat, instance, component))
        if not all(self.parts):
            raise ValueError("invalid log identity")
        self.root = home.directory("logs")
        self.path = self.root.joinpath(*self.parts[:3], self.parts[3] + ".jsonl")
        self._cached_total: int | None = None
        self._prepared = False
        self._size = 0
        self._stream = None

    def _usage(self) -> int | None:
        """Soft quota total, or None when the scan would delay the writer.

        The walk is best effort on purpose: a slow shared filesystem must never
        cost evidence, and the global cap is approximate anyway.
        """
        deadline = time.monotonic() + 0.2
        size, count = 0, 0
        for root, dirs, files in os.walk(self.root, followlinks=False):
            dirs[:] = [name for name in dirs if not (Path(root) / name).is_symlink()]
            count += len(dirs) + len(files)
            if count > 2000 or time.monotonic() > deadline:
                return None
            for name in files:
                path = Path(root) / name
                if path.is_symlink():
                    continue
                size += path.stat().st_size
        return size

    def write(self, line: bytes) -> None:
        if len(line) > min(4096, self.limits.max_bytes):
            raise OSError("log event exceeds size limit")
        if not self._prepared:
            self.home.directory("logs", create=True)
            if self._cached_total is None:
                self._cached_total = self._usage()
            validate_application_write(
                self.path, env={"RA2YR_AGENT_HOME": str(self.home.root)})
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            validate_application_write(
                self.path, env={"RA2YR_AGENT_HOME": str(self.home.root)})
            self._size = self.path.stat().st_size if self.path.exists() else 0
            self._prepared = True
        if (self._cached_total is not None
                and self._cached_total + len(line) > self.limits.total_bytes):
            raise OSError("log quota exhausted; historical runs were retained")
        if self._size and self._size + len(line) > self.limits.max_bytes:
            self._rotate()
            self._size = 0
            self._cached_total = self._usage()
        if self._stream is None:
            # One handle per stream: reopening per event is slow on shared
            # filesystems and costs evidence at process exit.
            self._stream = self.path.open("ab")
        self._stream.write(line)
        self._stream.flush()
        self._size += len(line)
        if self._cached_total is not None:
            self._cached_total += len(line)

    def _rotate(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        for index in range(self.limits.files - 1, 0, -1):
            older = self.path.with_name(self.path.name + f".{index}")
            source = self.path if index == 1 else self.path.with_name(
                self.path.name + f".{index-1}")
            validate_application_write(older, env={"RA2YR_AGENT_HOME": str(self.home.root)})
            validate_application_write(source, env={"RA2YR_AGENT_HOME": str(self.home.root)})
            if source.exists():
                source.replace(older)
        if self.limits.files == 1 and self.path.exists():
            self.path.write_bytes(b"")

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.flush()
            finally:
                self._stream.close()
                self._stream = None


class EventLog:
    def __init__(self, home: AgentHome, *, component: str = "python", seat: str = "unbound",
                 run_id: str | None = None, instance: str | None = None,
                 limits: LogLimits | None = None):
        self.run_id = token(run_id or os.environ.get("RA2YR_RUN_ID"), _RUN)
        self.seat = token(seat)
        self.instance = token(instance or os.environ.get("RA2YR_INSTANCE_ID"), _INSTANCE)
        self.component = token(component)
        self.limits = limits or LogLimits()
        self.writer = JsonlWriter(home, self.run_id, self.seat, self.instance,
                                  self.component, self.limits)
        self.queue: Queue[bytes] = Queue(self.limits.queue_size)
        self.dropped = 0
        self.errors = 0
        self.last_error: str | None = None
        self._closed = False
        self._guard = Lock()
        self._worker = Thread(target=self._run, name="ra2yr-log-writer", daemon=True)
        self._worker.start()

    def emit(self, phase: str, *, trace_id: str | None = None, **fields: Any) -> None:
        event: dict[str, Any] = {
            "schema_version": 1, "wall_time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "mono_ns": time.monotonic_ns(), "run_id": self.run_id, "seat": self.seat,
            "process_id": os.getpid(), "instance_id": self.instance,
            "build_id": token(os.environ.get("RA2YR_BUILD_ID")),
            "trace_id": token(trace_id, "") or current_trace(),
            "component": self.component, "phase": token(phase), "dropped": self.dropped,
        }
        for name, value in fields.items():
            if name not in _FIELDS:
                continue
            if isinstance(value, str):
                event[name] = token(value)
            elif value is None or type(value) in (int, bool):
                event[name] = value
            elif type(value) is float and value == value and abs(value) < 1e15:
                event[name] = round(value, 3)
        try:
            line = (json.dumps(event, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n").encode()
            if len(line) > 4096:
                self.dropped += 1
                return
            with self._guard:
                if self._closed:
                    self.dropped += 1
                    return
                self.queue.put_nowait(line)
        except (Full, ValueError, TypeError):
            self.dropped += 1

    def _run(self):
        while True:
            try:
                line = self.queue.get(timeout=0.05)
            except Empty:
                if self._closed:
                    return
                continue
            try:
                self.writer.write(line)
            except (OSError, ValueError):
                self.errors += 1
                self.dropped += 1
                self.last_error = "log_write_failed"
                if self.errors == 1:
                    try:
                        print("RA2YR logging unavailable or quota exhausted; events may be lost", file=sys.stderr)
                    except OSError:
                        pass
            finally:
                self.queue.task_done()

    def status(self) -> dict[str, Any]:
        return {"enabled": True, "run_id": self.run_id, "seat": self.seat,
                "instance_id": self.instance, "path": str(self.writer.path),
                "queued": self.queue.qsize(), "dropped": self.dropped,
                "write_errors": self.errors, "last_error": self.last_error}

    def flush(self, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        with self.queue.all_tasks_done:
            while self.queue.unfinished_tasks:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise StorageError("log flush timed out")
                self.queue.all_tasks_done.wait(remaining)
        if self.errors or self.dropped:
            raise StorageError("log evidence is incomplete; inspect logging status")

    def close(self, timeout: float = 5.0) -> None:
        with self._guard:
            self._closed = True
        self._worker.join(timeout=timeout)
        try:
            self.writer.close()
        except OSError:
            pass


_LOGS: dict[tuple[str, str, str], EventLog] = {}
_LOG_LOCK = Lock()
_WARNED = False


def get_log(*, seat: str | None = None) -> EventLog | None:
    global _WARNED
    if not os.environ.get("RA2YR_AGENT_HOME"):
        return None
    try:
        home = AgentHome.from_env()
        selected = token(seat or os.environ.get("RA2YR_SEAT"), "unbound")
        key = (str(home.root), token(os.environ.get("RA2YR_RUN_ID"), _RUN), selected)
        with _LOG_LOCK:
            if key not in _LOGS:
                _LOGS[key] = EventLog(home, run_id=key[1], seat=selected, limits=LogLimits.from_env())
            return _LOGS[key]
    except (OSError, ValueError):
        if not _WARNED:
            _WARNED = True
            print("RA2YR logging disabled: invalid or inaccessible application home", file=sys.stderr)
        return None


def record(phase: str, *, seat: str | None = None, trace_id: str | None = None, **fields: Any) -> None:
    try:
        log = get_log(seat=seat)
        if log is not None:
            log.emit(phase, trace_id=trace_id, **fields)
    except Exception:
        # Evidence collection must not become a second command failure path.
        return


def close_logs() -> None:
    with _LOG_LOCK:
        logs = tuple(_LOGS.values())
        _LOGS.clear()
    for log in logs:
        log.close()


atexit.register(close_logs)
