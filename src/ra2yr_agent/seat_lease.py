"""Per-seat write lease that serializes game_python write flows.

Reads never take the lease.  A write takes it for one semantic flow: a single
gated RPC, or several RPCs inside ``game.exclusive()``.  The lease only orders
Python writers; the game keeps running while a flow owns it.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Iterator


class SeatBusyError(RuntimeError):
    """Another owner holds the seat's write lease."""

    def __init__(self, owner: str, holder: str, since: float) -> None:
        self.owner = owner
        self.holder = holder
        self.since = since
        super().__init__(f"seat write lease is held by {holder} "
                         f"since {since:.1f} (wanted {owner})")


class SeatClosedError(RuntimeError):
    """The seat's lease is closed or poisoned and accepts no new owner."""

    def __init__(self, reason: str = "") -> None:
        self.reason = reason
        super().__init__("seat write lease is closed" +
                         (f": {reason}" if reason else ""))


class SeatWriteGate:
    """Reentrant owner-token lease for one seat's Python write flows.

    ``acquire`` fails immediately with ``SeatBusyError`` when another owner
    holds the lease and ``timeout`` is zero; otherwise it waits at most
    ``timeout`` seconds.  ``close`` refuses new owners but never takes the
    lease away from the current one, so an in-flight write can finish and
    release.  ``poison`` is the stronger form for a write whose end cannot be
    confirmed: it refuses new owners while leaving the holder in place.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition(threading.Lock())
        self._owner: str | None = None
        self._depth = 0
        self._since = 0.0
        self._closed = False
        self._reason = ""
        self._waiting = 0

    def acquire(self, owner: str, *, timeout: float = 0.0) -> None:
        if not isinstance(owner, str) or not owner:
            raise ValueError("owner must be a nonempty string")
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._condition:
            if self._closed:
                raise SeatClosedError(self._reason)
            if self._owner == owner:
                self._depth += 1
                return
            if self._owner is None:
                self._take(owner)
                return
            self._waiting += 1
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise SeatBusyError(owner, self._owner, self._since)
                    self._condition.wait(remaining)
                    if self._closed:
                        raise SeatClosedError(self._reason)
                    if self._owner == owner:
                        self._depth += 1
                        return
                    if self._owner is None:
                        self._take(owner)
                        return
            finally:
                self._waiting -= 1

    def release(self, owner: str) -> None:
        with self._condition:
            if self._owner != owner:
                raise ValueError(
                    f"seat write lease is held by {self._owner!r}, not {owner!r}")
            self._depth -= 1
            if self._depth <= 0:
                self._owner = None
                self._depth = 0
                self._since = 0.0
                self._condition.notify_all()

    def release_all(self, owner: str) -> None:
        """Drop every nesting level the owner holds; other owners are untouched."""
        with self._condition:
            if self._owner == owner:
                self._owner = None
                self._depth = 0
                self._since = 0.0
                self._condition.notify_all()

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()

    def poison(self, reason: str) -> None:
        with self._condition:
            self._closed = True
            self._reason = str(reason)
            self._condition.notify_all()

    def snapshot(self) -> dict[str, object]:
        with self._condition:
            return {"owner": self._owner, "depth": self._depth,
                    "since": self._since, "closed": self._closed,
                    "reason": self._reason, "waiting": self._waiting}

    @contextmanager
    def flow(self, owner: str, *, timeout: float = 2.0) -> Iterator[None]:
        self.acquire(owner, timeout=timeout)
        try:
            yield
        finally:
            self.release(owner)

    def _take(self, owner: str) -> None:
        self._owner = owner
        self._depth = 1
        self._since = time.monotonic()
