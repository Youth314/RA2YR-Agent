"""Per-seat action runtime: one event loop, one command writer, many actions.

The runtime is deliberately small: it schedules action functions, serialises
writes through a command gateway, and turns game events into triggers. Policy
(timers, tactics, retries) belongs to the actions themselves.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import logging
import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class Trigger:
    """Why an action is running right now."""

    kind: str
    payload: Any = None


class CommandGateway:
    """One worker thread; every game mutation from this seat goes through it."""

    def __init__(self, name: str = "command") -> None:
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=f"ra2yr-{name}",
                                        daemon=True)
        self._closed = False
        self._thread.start()

    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> concurrent.futures.Future:
        if self._closed:
            raise RuntimeError("command gateway is closed")
        future: concurrent.futures.Future = concurrent.futures.Future()
        self._queue.put((fn, args, kwargs, future))
        return future

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            fn, args, kwargs, future = item
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(fn(*args, **kwargs))
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                future.set_exception(exc)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        self._thread.join(timeout=5.0)


class ActionContext:
    """The narrow surface actions may use."""

    def __init__(self, runtime: ActionRuntime, action: Any) -> None:
        self.runtime = runtime
        self.action = action

    @property
    def port(self) -> Any:
        return self.runtime.port

    @property
    def world(self) -> Any:
        return self.runtime.port

    async def wait_frames(self, count: int, *, timeout: float | None = None) -> int:
        return await asyncio.to_thread(self.runtime.port.wait_frames, count,
                                       timeout=timeout)

    def frames(self, *, timeout: float | None = None) -> Any:
        return self.runtime.frames(timeout=timeout)

    async def command(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        future = self.runtime.gateway.submit(fn, *args, **kwargs)
        return await asyncio.wrap_future(future)

    async def call(self, action_id: str, payload: Any = None) -> Any:
        action = self.runtime.action(action_id)
        return await self.runtime.invoke(action, Trigger("call", payload))

    def require(self, action_id: str) -> Any:
        return self.runtime.action(action_id)

    def notify(self, *, notice: str, data: dict[str, Any] | None = None,
               urgent: bool = False, frame: int | None = None) -> None:
        self.runtime.port.notify_agent(notice=notice, data=data, urgent=urgent,
                                       frame=frame)

    def log(self, phase: str, **fields: Any) -> None:
        LOG.info("%s %s %s", self.action.name, phase, fields)


class ActionRuntime:
    """Owns one seat's loop, tasks and command gateway."""

    def __init__(self, port: Any, actions: Any = (),
                 gateway: CommandGateway | None = None) -> None:
        self.port = port
        self.gateway = gateway or CommandGateway()
        self._actions = {getattr(action, "id", "") or action.name: action
                         for action in actions}
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="ra2yr-actions",
                                        daemon=True)
        self._ready = threading.Event()
        self._closed = False
        self._tasks: set[asyncio.Task] = set()
        self._unsubscribe: Callable[[], None] | None = None
        self._started = False
        self._state_lock = threading.RLock()

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        with self._state_lock:
            if self._started:
                return
            self._started = True
            self._thread.start()
            self._ready.wait(timeout=5.0)
            subscribe = getattr(self.port, "subscribe_events", None)
            if callable(subscribe):
                self._unsubscribe = subscribe(self.dispatch_event)

    def close(self) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
        unsubscribe, self._unsubscribe = self._unsubscribe, None
        if callable(unsubscribe):
            unsubscribe()
        for task in list(self._tasks):
            self._loop.call_soon_threadsafe(task.cancel)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5.0)
        self.gateway.close()

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()
        pending = [task for task in asyncio.all_tasks(self._loop) if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.close()

    # -- dispatch ----------------------------------------------------------

    def action(self, action_id: str) -> Any:
        action = self._actions.get(action_id)
        if action is None:
            raise KeyError(f"unknown action: {action_id}")
        return action

    def actions(self) -> dict[str, Any]:
        return dict(self._actions)

    def invoke(self, action: Any, trigger: Trigger) -> Any:
        """Schedule one action and return a concurrent future."""
        if self._closed:
            raise RuntimeError("action runtime is closed")
        return asyncio.run_coroutine_threadsafe(self._invoke(action, trigger),
                                                self._loop)

    async def _invoke(self, action: Any, trigger: Trigger) -> Any:
        runner = getattr(action, "run", None)
        context = ActionContext(self, action)
        if runner is not None:
            value = runner(context, trigger)
            if inspect.isawaitable(value):
                return await value
            return value
        invoke = getattr(action, "invoke", None)
        if invoke is not None:
            return await asyncio.to_thread(invoke, self.port, trigger.payload or {})
        raise TypeError(f"action {action.name} has no run or invoke")

    def dispatch_event(self, event: dict[str, Any]) -> None:
        """Send one game event to every action that subscribes to its name."""
        name = event.get("event")
        if not self._closed:
            asyncio.run_coroutine_threadsafe(self._dispatch_event(event, name),
                                             self._loop)

    async def _dispatch_event(self, event: dict[str, Any], name: Any) -> None:
        for action in self._actions.values():
            if name not in tuple(getattr(action, "events", ()) or ()):
                continue
            handler = getattr(action, "on_event", None)
            if callable(handler):
                await asyncio.to_thread(handler, self.port, event)
                continue
            runner = getattr(action, "run", None)
            if runner is not None:
                await self._supervise(self._invoke(action, Trigger("event", event)))

    def start_action(self, action_id: str, payload: Any = None) -> concurrent.futures.Future:
        """Run a background action instance; the caller may cancel it later."""
        action = self.action(action_id)
        return asyncio.run_coroutine_threadsafe(
            self._supervise(self._invoke(action, Trigger("start", payload))),
            self._loop)

    async def _supervise(self, awaitable: Any) -> Any:
        task = asyncio.ensure_future(awaitable)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        try:
            return await task
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - one action must not stop the loop
            LOG.exception("action failed")
            raise

    def frames(self, *, timeout: float | None = None) -> Any:
        """Async iterator over observed frame advances."""
        return _Frames(self.port, timeout=timeout)


class _Frames:
    def __init__(self, port: Any, *, timeout: float | None) -> None:
        self._port = port
        self._timeout = timeout

    def __aiter__(self) -> "_Frames":
        return self

    async def __anext__(self) -> int:
        try:
            return await asyncio.to_thread(self._port.wait_frames, 1,
                                           timeout=self._timeout)
        except TimeoutError as exc:
            raise StopAsyncIteration from exc
