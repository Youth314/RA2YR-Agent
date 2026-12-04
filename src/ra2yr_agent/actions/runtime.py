"""Per-seat action runtime: one event loop, one command writer, many actions.

The runtime owns the instance registry exposed through ``EnginePort.actions``:
every dispatch becomes an :class:`ActionInstance`, background actions return it
immediately, and Actions can start or stop other Actions from their context.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
import logging
import queue
import threading
import time
from dataclasses import dataclass
from collections.abc import Mapping
from typing import Any, Callable

from .host import (DEFAULT_KEEP_FINISHED, TERMINAL, ActionHostUnavailable,
                   ActionInstance, summarize)

LOG = logging.getLogger(__name__)


def _validate_payload(action: Any, payload: Any) -> None:
    """Run the same schema/domain validation before composed dispatches."""
    validator = getattr(action, "validate", None)
    if callable(validator) and isinstance(payload, Mapping):
        validator(payload)


def _identity(action: Any) -> str:
    value = getattr(action, "identity", None)
    if isinstance(value, str) and value:
        return value
    value = getattr(action, "id", None)
    return value if isinstance(value, str) and value else action.name


@dataclass(frozen=True)
class Trigger:
    """Why an action is running right now."""

    kind: str
    payload: Any = None
    parent: str | None = None


class CommandGateway:
    """One worker thread; every game mutation from this seat goes through it."""

    def __init__(self, name: str = "command") -> None:
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=f"ra2yr-{name}",
                                        daemon=True)
        self._closed = False
        self.last_origin: str | None = None
        self._lock = threading.Lock()
        self._thread.start()

    def submit(self, fn: Callable[..., Any], *args: Any, origin: str | None = None,
               **kwargs: Any) -> concurrent.futures.Future:
        with self._lock:
            if self._closed:
                raise RuntimeError("command gateway is closed")
            future: concurrent.futures.Future = concurrent.futures.Future()
            self._queue.put((fn, args, kwargs, future, origin))
            return future

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            fn, args, kwargs, future, origin = item
            if not future.set_running_or_notify_cancel():
                continue
            self.last_origin = origin
            LOG.debug("command origin=%s target=%r", origin, fn)
            try:
                future.set_result(fn(*args, **kwargs))
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                future.set_exception(exc)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._queue.put(None)
        self._thread.join(timeout=5.0)


class _ActionsView:
    """``ctx.actions``: same host API, with the current instance as parent."""

    def __init__(self, runtime: "ActionRuntime", parent: str) -> None:
        self._runtime = runtime
        self._parent = parent

    def start(self, action_id: str, payload: Any = None) -> dict[str, Any]:
        return self._runtime.start(action_id, payload, parent=self._parent)

    def stop(self, instance_id: str) -> dict[str, Any]:
        return self._runtime.stop(instance_id)

    def list(self, *, include_finished: bool = False) -> list[dict[str, Any]]:
        return self._runtime.list(include_finished=include_finished)

    def get(self, instance_id: str) -> dict[str, Any]:
        return self._runtime.get(instance_id)


class ActionContext:
    """The narrow surface actions may use."""

    def __init__(self, runtime: "ActionRuntime", action: Any,
                 instance: ActionInstance) -> None:
        self.runtime = runtime
        self.action = action
        self.instance = instance

    @property
    def port(self) -> Any:
        return self.runtime.port

    @property
    def world(self) -> Any:
        return self.runtime.port

    @property
    def actions(self) -> _ActionsView:
        return _ActionsView(self.runtime, self.instance.id)

    async def wait_frames(self, count: int, *, timeout: float | None = None) -> int:
        return await asyncio.to_thread(self.runtime.port.wait_frames, count,
                                       timeout=timeout)

    def frames(self, *, timeout: float | None = None) -> Any:
        return self.runtime.frames(timeout=timeout)

    async def command(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        origin = f"{_identity(self.action)}#{self.instance.id}"
        future = self.runtime.gateway.submit(fn, *args, origin=origin, **kwargs)
        return await asyncio.wrap_future(future)

    async def call(self, action_id: str, payload: Any = None) -> Any:
        action = self.runtime.action(action_id)
        _validate_payload(action, payload)
        trigger = Trigger("action_call", payload, self.instance.id)
        child = self.runtime._new_instance(_identity(action), trigger)
        task = asyncio.ensure_future(self.runtime._run_instance(child, action, trigger))
        return await task

    def require(self, action_id: str) -> Any:
        return self.runtime.action(action_id)

    def notify(self, *, notice: str, data: dict[str, Any] | None = None,
               urgent: bool = False, frame: int | None = None) -> None:
        self.runtime.port.notify_agent(notice=notice, data=data, urgent=urgent,
                                       frame=frame)

    def log(self, phase: str, **fields: Any) -> None:
        LOG.info("%s %s %s", self.action.name, phase, fields)


class ActionRuntime:
    """Owns one seat's loop, instances, tasks and command gateway."""

    def __init__(self, port: Any, actions: Any = (),
                 gateway: CommandGateway | None = None,
                 *, keep_finished: int = DEFAULT_KEEP_FINISHED) -> None:
        self.port = port
        self.gateway = gateway or CommandGateway()
        self._actions = {getattr(action, "id", "") or action.name: action
                         for action in actions}
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="ra2yr-actions",
                                        daemon=True)
        self._ready = threading.Event()
        self._closed = False
        self._tasks: dict[str, asyncio.Task] = {}
        self._futures: dict[str, concurrent.futures.Future] = {}
        self._instances: dict[str, ActionInstance] = {}
        self._instances_lock = threading.RLock()
        self._keep_finished = keep_finished
        self._unsubscribe: Callable[[], None] | None = None
        self._started = False
        self._state_lock = threading.RLock()

    # -- lifecycle ---------------------------------------------------------

    def launch(self) -> None:
        """Start the loop and subscribe to game events."""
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
        with self._instances_lock:
            now, frame = time.time(), getattr(self.port, "frame", None)
            for instance in self._instances.values():
                if instance.state not in TERMINAL:
                    instance.state = "cancelled"
                    instance.ended_at = now
                    instance.ended_frame = frame
            futures = list(self._futures.values())
        for future in futures:
            future.cancel()
        with self._instances_lock:
            self._futures.clear()
        if not self._loop.is_closed():
            try:
                self._loop.call_soon_threadsafe(self._loop.stop)
            except RuntimeError:
                pass
        if self._thread.is_alive():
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

    # -- catalogue ---------------------------------------------------------

    def action(self, action_id: str) -> Any:
        action = self._actions.get(action_id)
        if action is None:
            raise KeyError(f"unknown action: {action_id}")
        return action

    def actions(self) -> dict[str, Any]:
        return dict(self._actions)

    def replace_actions(self, actions: Any) -> None:
        """Swap the catalogue for new dispatches; running instances keep theirs."""
        with self._instances_lock:
            self._actions = {getattr(action, "id", "") or action.name: action
                             for action in actions}

    # -- instances ---------------------------------------------------------

    def _new_instance(self, action_id: str, trigger: Trigger,
                      mode: str = "async") -> ActionInstance:
        instance = ActionInstance.new(action_id, trigger.kind, trigger.parent, mode)
        with self._instances_lock:
            self._instances[instance.id] = instance
            self._prune_locked()
        return instance

    def _prune_locked(self) -> None:
        finished = [item for item in self._instances.values()
                    if item.state in TERMINAL]
        if len(finished) <= self._keep_finished:
            return
        finished.sort(key=lambda item: item.ended_at or 0.0)
        for item in finished[:len(finished) - self._keep_finished]:
            self._instances.pop(item.id, None)

    def get(self, instance_id: str) -> dict[str, Any]:
        with self._instances_lock:
            instance = self._instances.get(instance_id)
            if instance is None:
                raise KeyError(f"unknown action instance: {instance_id}")
            return instance.to_dict()

    def list(self, *, include_finished: bool = False) -> list[dict[str, Any]]:
        with self._instances_lock:
            items = list(self._instances.values())
        if not include_finished:
            items = [item for item in items if item.state not in TERMINAL]
        items.sort(key=lambda item: item.started_at)
        return [item.to_dict() for item in items]

    def start(self, action_id: str, payload: Any = None, *,
              parent: str | None = None, trigger: str = "action_call") -> dict[str, Any]:
        """Start an instance and return immediately; used by tools and Actions."""
        if self._closed:
            raise RuntimeError("action runtime is closed")
        action = self.action(action_id)
        _validate_payload(action, payload)
        mode = "async" if getattr(action, "run", None) is not None else "sync"
        trig = Trigger(trigger, payload, parent)
        with self._instances_lock:
            if parent is not None:
                parent_instance = self._instances.get(parent)
                if parent_instance is not None and parent_instance.state in (
                        *TERMINAL, "cancelling"):
                    raise RuntimeError(f"parent instance {parent} is stopping")
            if getattr(action, "background", False) and not getattr(action, "multi_instance", False):
                running = [item for item in self._instances.values()
                           if item.action_id == action_id and item.state not in TERMINAL]
                if running:
                    info = running[-1].to_dict()
                    info["already_running"] = True
                    return info
            instance = self._new_instance(action_id, trig, mode)
        future = asyncio.run_coroutine_threadsafe(
            self._run_instance(instance, action, trig), self._loop)
        with self._instances_lock:
            self._futures[instance.id] = future
        future.instance_id = instance.id
        future.add_done_callback(
            lambda _f, iid=instance.id: self._forget_future(iid))
        return instance.to_dict()

    def stop(self, instance_id: str) -> dict[str, Any]:
        """Cancel an instance and its children; idempotent for terminal ones."""
        with self._instances_lock:
            instance = self._instances.get(instance_id)
            if instance is None:
                raise KeyError(f"unknown action instance: {instance_id}")
            if instance.state in TERMINAL:
                return instance.to_dict()
            children = [item.id for item in self._instances.values()
                        if item.parent == instance_id and item.state not in TERMINAL]
        with self._instances_lock:
            if instance.mode == "sync" and instance.state == "running":
                instance.state = "cancelling"
                return instance.to_dict()
            instance.state = "cancelled"
            instance.ended_at = time.time()
            instance.ended_frame = getattr(self.port, "frame", None)
        for child in children:
            try:
                self.stop(child)
            except KeyError:
                pass
        future = self._futures.get(instance_id)
        if future is not None:
            future.cancel()
        task = self._tasks.get(instance_id)
        if task is not None:
            try:
                self._loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass
        return instance.to_dict()

    def invoke(self, action: Any, trigger: Trigger) -> concurrent.futures.Future:
        """Run one action and return a future for its result; records an instance."""
        if self._closed:
            raise RuntimeError("action runtime is closed")
        mode = "async" if getattr(action, "run", None) is not None else "sync"
        instance = self._new_instance(_identity(action), trigger, mode)
        future = asyncio.run_coroutine_threadsafe(
            self._run_instance(instance, action, trigger), self._loop)
        with self._instances_lock:
            self._futures[instance.id] = future
        future.instance_id = instance.id
        future.add_done_callback(
            lambda _f, iid=instance.id: self._forget_future(iid))
        return future

    def _forget_future(self, instance_id: str) -> None:
        with self._instances_lock:
            self._futures.pop(instance_id, None)

    async def _run_instance(self, instance: ActionInstance, action: Any,
                            trigger: Trigger) -> Any:
        with self._instances_lock:
            if instance.state == "cancelled":
                return None
            instance.state = "running"
            instance.started_frame = getattr(self.port, "frame", None)
        task = asyncio.current_task()
        if task is not None:
            with self._instances_lock:
                self._tasks[instance.id] = task
        try:
            value = await self._invoke(action, trigger, instance)
            with self._instances_lock:
                if instance.state in ("cancelled", "cancelling"):
                    instance.state = "cancelled"
                    instance.ended_at = time.time()
                    instance.ended_frame = getattr(self.port, "frame", None)
                    return None
                instance.state = "succeeded"
                instance.ended_at = time.time()
                instance.ended_frame = getattr(self.port, "frame", None)
                instance.result = summarize(value)
                self._finish_locked(instance)
            return value
        except asyncio.CancelledError:
            with self._instances_lock:
                instance.state = "cancelled"
                instance.ended_at = time.time()
                instance.ended_frame = getattr(self.port, "frame", None)
                self._finish_locked(instance)
            raise
        except Exception as exc:  # noqa: BLE001 - recorded for list/get
            with self._instances_lock:
                if instance.state in ("cancelled", "cancelling"):
                    instance.state = "cancelled"
                    instance.ended_at = time.time()
                    instance.ended_frame = getattr(self.port, "frame", None)
                    return None
                instance.state = "failed"
                instance.ended_at = time.time()
                instance.ended_frame = getattr(self.port, "frame", None)
                instance.error = f"{type(exc).__name__}: {exc}"[:500]
                self._finish_locked(instance)
            raise
        finally:
            with self._instances_lock:
                self._tasks.pop(instance.id, None)
                self._futures.pop(instance.id, None)

    def _finish_locked(self, instance: ActionInstance) -> None:
        self._prune_locked()

    async def _invoke(self, action: Any, trigger: Trigger,
                      instance: ActionInstance) -> Any:
        runner = getattr(action, "run", None)
        context = ActionContext(self, action, instance)
        if runner is not None:
            value = runner(context, trigger)
            if inspect.isawaitable(value):
                return await value
            return value
        invoke = getattr(action, "invoke", None)
        if invoke is not None:
            return await asyncio.to_thread(invoke, self.port, trigger.payload or {})
        handler = getattr(action, "on_event", None)
        if handler is not None and trigger.kind == "event":
            return await asyncio.to_thread(handler, self.port, trigger.payload or {})
        raise TypeError(f"action {action.name} has no run or invoke")

    # -- events ------------------------------------------------------------

    def dispatch_event(self, event: dict[str, Any]) -> None:
        """Send one game event to every action that subscribes to its name."""
        name = event.get("event")
        if not self._closed and not self._loop.is_closed():
            try:
                asyncio.run_coroutine_threadsafe(self._dispatch_event(event, name),
                                                 self._loop)
            except RuntimeError:
                return

    async def _dispatch_event(self, event: dict[str, Any], name: Any) -> None:
        for action in self._actions.values():
            if name not in tuple(getattr(action, "events", ()) or ()):
                continue
            trigger = Trigger("event", event)
            if getattr(action, "background", False):
                self.start(_identity(action), event, trigger="event")
                continue
            instance = self._new_instance(_identity(action), trigger)
            try:
                await self._run_instance(instance, action, trigger)
            except Exception:  # noqa: BLE001 - one handler must not stop the rest
                LOG.exception("event action failed")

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


__all__ = ["ActionContext", "ActionHostUnavailable", "ActionRuntime", "CommandGateway",
           "Trigger"]
