"""Per-session game-event ledger, subscriptions and model notifications."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from threading import RLock
from typing import Any, Callable, Mapping

#: Per-session retention. The ledger is an observation aid, not a durable
#: event store; old entries are evicted without blocking the receiver.
EVENT_LEDGER_SIZE = 2048
DEFAULT_POLL_LIMIT = 100
MAX_POLL_LIMIT = 500


@dataclass(frozen=True)
class EventRecord:
    """One event as seen by this session, with a session-local cursor id."""

    id: int
    event: str
    frame: int | None
    data: Mapping[str, Any]
    interrupt: bool = False
    perception: tuple[Mapping[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        result = {"id": self.id, "event": self.event, "frame": self.frame,
                  "data": deepcopy(dict(self.data)),
                  "interrupt": self.interrupt}
        if self.perception:
            result["perception"] = [deepcopy(dict(item))
                                    for item in self.perception]
        return result


class EventHub:
    def __init__(self, notify: Callable[[str, dict[str, Any]], None],
                 *, ledger_size: int = EVENT_LEDGER_SIZE,
                 perception: Callable[[str, Mapping[str, Any]], tuple[Mapping[str, Any], ...]] | None = None) -> None:
        if isinstance(ledger_size, bool) or not isinstance(ledger_size, int) \
                or ledger_size < 1:
            raise ValueError("ledger_size must be a positive integer")
        self._notify = notify
        self._lock = RLock()
        self._subs: dict[str, dict[str, dict[str, Any]]] = {}
        self._ledgers: dict[str, deque[EventRecord]] = {}
        self._next_ids: dict[str, int] = {}
        self._ledger_size = ledger_size
        self._perception = perception
        self._dropped: dict[str, int] = {}
        self._muted: dict[str, set[str]] = {}

    def subscribe(self, client: str, *, name: str,
                  types: list[str] | None = None,
                  where: Mapping[str, Any] | None = None,
                  cooldown_frames: int = 0,
                  wake: bool = True) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise ValueError("subscription name must be a nonempty string")
        if (isinstance(cooldown_frames, bool) or
                not isinstance(cooldown_frames, int) or cooldown_frames < 0):
            raise ValueError("cooldown_frames must be a nonnegative integer")
        if not isinstance(wake, bool):
            raise ValueError("wake must be a boolean")
        spec = {"name": name, "types": tuple(types or ()),
                "where": dict(where or {}),
                "cooldown_frames": int(cooldown_frames),
                "wake": wake,
                "last_frame": None}
        with self._lock:
            self._subs.setdefault(client, {})[name] = spec
        return {k: v for k, v in spec.items() if k != "last_frame"}

    def unsubscribe(self, client: str, name: str) -> dict[str, Any]:
        with self._lock:
            removed = self._subs.get(client, {}).pop(name, None)
        return {"name": name, "removed": removed is not None}

    def list(self, client: str) -> list[dict[str, Any]]:
        with self._lock:
            return [{k: v for k, v in spec.items() if k != "last_frame"}
                    for spec in self._subs.get(client, {}).values()]

    def clear(self, client: str) -> None:
        """Drop subscriptions, mutes and ledger state for a session."""
        with self._lock:
            self._subs.pop(client, None)
            self._ledgers.pop(client, None)
            self._next_ids.pop(client, None)
            self._dropped.pop(client, None)
            self._muted.pop(client, None)

    def clear_ledger(self, client: str) -> None:
        """Drop recorded facts and cursors; session subscriptions and mutes stay."""
        with self._lock:
            self._ledgers.pop(client, None)
            self._next_ids.pop(client, None)
            self._dropped.pop(client, None)

    def mute(self, client: str, name: str, *, on: bool = True) -> dict[str, Any]:
        """Mute or unmute one event/notice name for a session."""
        if not isinstance(name, str) or not name:
            raise ValueError("mute name must be a nonempty string")
        if not isinstance(on, bool):
            raise ValueError("on must be a boolean")
        with self._lock:
            names = self._muted.setdefault(client, set())
            if on:
                names.add(name)
            else:
                names.discard(name)
        return {"name": name, "muted": on}

    def list_mutes(self, client: str) -> list[str]:
        with self._lock:
            return sorted(self._muted.get(client, ()))

    def is_muted(self, client: str, name: str) -> bool:
        with self._lock:
            return name in self._muted.get(client, ())

    def notify(self, client: str, message: str,
               data: Mapping[str, Any] | None = None,
               urgent: bool = False) -> dict[str, Any]:
        if not isinstance(message, str):
            raise ValueError("message must be a string")
        if not isinstance(urgent, bool):
            raise ValueError("urgent must be a boolean")
        envelope = {"notice": "model_notify", "target": client,
                    "message": message, "data": dict(data or {}),
                    "urgent": urgent}
        self._notify(client, envelope)
        return {"sent": True}

    def handle(self, client: str, event: Mapping[str, Any]) -> None:
        """Record one event and notify matching subscriptions.

        Recording happens before matching, so a session can poll an event it
        did not subscribe to. ``wake=False`` subscriptions still consume the
        cooldown and update their last frame, but do not write to the model.
        """
        if not isinstance(event, Mapping):
            return
        event_name = event.get("event")
        if not isinstance(event_name, str) or not event_name:
            return
        payload = event.get("data") if isinstance(event.get("data"), Mapping) else {}
        frame = event.get("frame")
        if isinstance(frame, bool) or not isinstance(frame, int):
            frame = None
        record = self._record(client, event_name, frame, payload,
                              bool(event.get("interrupt")))
        with self._lock:
            specs = list(self._subs.get(client, {}).values())
        for spec in specs:
            if spec["types"] and event_name not in spec["types"]:
                continue
            if spec["where"] and any(payload.get(k) != v
                                     for k, v in spec["where"].items()):
                continue
            if (spec["cooldown_frames"] and frame is not None and
                    spec["last_frame"] is not None and
                    frame - spec["last_frame"] < spec["cooldown_frames"]):
                continue
            spec["last_frame"] = frame
            if not spec["wake"] or self.is_muted(client, event_name):
                continue
            envelope = {
                "notice": "game_event",
                "target": client,
                "subscription": spec["name"],
                "event": event_name,
                "frame": frame,
                "data": deepcopy(dict(payload)),
                "interrupt": bool(event.get("interrupt")),
                "id": record.id,
            }
            if record.perception:
                envelope["perception"] = [deepcopy(dict(item))
                                          for item in record.perception]
            self._notify(client, envelope)

    def poll(self, client: str, *, after_id: int = 0,
             limit: int = DEFAULT_POLL_LIMIT,
             types: list[str] | None = None,
             where: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Return retained events after a cursor without waking the model."""
        if (isinstance(after_id, bool) or not isinstance(after_id, int)
                or after_id < 0):
            raise ValueError("after_id must be a nonnegative integer")
        if (isinstance(limit, bool) or not isinstance(limit, int)
                or not 1 <= limit <= MAX_POLL_LIMIT):
            raise ValueError(f"limit must be between 1 and {MAX_POLL_LIMIT}")
        wanted = tuple(str(name) for name in (types or ()))
        with self._lock:
            records = list(self._ledgers.get(client, ()))
            next_id = self._next_ids.get(client, 1)
            dropped = self._dropped.get(client, 0)
        first_id = records[0].id if records else next_id
        gap = bool(records) and after_id < first_id - 1
        selected = []
        for record in records:
            if record.id <= after_id:
                continue
            if wanted and record.event not in wanted:
                continue
            if where and any(record.data.get(k) != v for k, v in where.items()):
                continue
            selected.append(record)
            if len(selected) >= limit:
                break
        return {
            "events": [record.as_dict() for record in selected],
            "latest_id": next_id - 1,
            "next_after_id": selected[-1].id if selected else after_id,
            "first_id": records[0].id if records else None,
            "gap": gap,
            "dropped": dropped,
        }

    def _record(self, client: str, event: str, frame: int | None,
                data: Mapping[str, Any], interrupt: bool) -> EventRecord:
        with self._lock:
            ledger = self._ledgers.get(client)
            if ledger is None:
                ledger = deque(maxlen=self._ledger_size)
                self._ledgers[client] = ledger
                self._next_ids[client] = 1
                self._dropped[client] = 0
            record_id = self._next_ids[client]
            self._next_ids[client] = record_id + 1
            hints = ()
            if self._perception is not None:
                try:
                    hints = tuple(self._perception(event, data))
                except Exception:
                    hints = ()
            record = EventRecord(record_id, event, frame, deepcopy(dict(data)),
                                 interrupt, hints)
            if len(ledger) == ledger.maxlen:
                self._dropped[client] += 1
            ledger.append(record)
            return record
