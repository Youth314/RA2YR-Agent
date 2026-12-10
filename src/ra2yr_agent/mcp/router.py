"""Per-session execution lanes for MCP tool calls.

Each session gets one serial lane. Different sessions never share that lane, so
one seat's long-running script cannot block another seat's tools.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import RLock
from typing import Any, Callable


class SessionRouter:
    def __init__(self, *, name: str = "session") -> None:
        self._name = name
        self._lock = RLock()
        self._lanes: dict[str, ThreadPoolExecutor] = {}
        self._global = ThreadPoolExecutor(max_workers=1,
                                          thread_name_prefix=f"{name}-global")
        self._closed = False

    def submit(self, session: str | None, fn: Callable[..., Any],
               *args: Any, **kwargs: Any) -> Future:
        key = session or "<anonymous>"
        with self._lock:
            if self._closed:
                raise RuntimeError("session router is closed")
            lane = self._lanes.get(key)
            if lane is None:
                lane = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix=f"{self._name}-{key[:12]}")
                self._lanes[key] = lane
        return lane.submit(fn, *args, **kwargs)

    def submit_global(self, fn: Callable[..., Any], *args: Any,
                      **kwargs: Any) -> Future:
        with self._lock:
            if self._closed:
                raise RuntimeError("session router is closed")
        return self._global.submit(fn, *args, **kwargs)

    def close(self, *, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
            lanes, self._lanes = list(self._lanes.values()), {}
            global_lane = self._global
        for lane in lanes:
            lane.shutdown(wait=wait)
        global_lane.shutdown(wait=wait)
