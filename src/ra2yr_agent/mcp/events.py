"""Per-session game-event subscriptions and model wake notifications."""

from __future__ import annotations

from copy import deepcopy
from threading import RLock
from typing import Any, Callable, Mapping


class EventHub:
    def __init__(self, notify: Callable[[str, dict[str, Any]], None]) -> None:
        self._notify = notify
        self._lock = RLock()
        self._subs: dict[str, dict[str, dict[str, Any]]] = {}

    def subscribe(self, client: str, *, name: str,
                  types: list[str] | None = None,
                  where: Mapping[str, Any] | None = None,
                  cooldown_frames: int = 0) -> dict[str, Any]:
        if not isinstance(name, str) or not name:
            raise ValueError("subscription name must be a nonempty string")
        if (isinstance(cooldown_frames, bool) or
                not isinstance(cooldown_frames, int) or cooldown_frames < 0):
            raise ValueError("cooldown_frames must be a nonnegative integer")
        spec = {"name": name, "types": tuple(types or ()),
                "where": dict(where or {}),
                "cooldown_frames": int(cooldown_frames),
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
        with self._lock:
            self._subs.pop(client, None)

    def notify(self, client: str, message: str,
               data: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(message, str):
            raise ValueError("message must be a string")
        envelope = {"notice": "model_notify", "target": client,
                    "message": message, "data": dict(data or {})}
        self._notify(client, envelope)
        return {"sent": True}

    def handle(self, client: str, event: Mapping[str, Any]) -> None:
        if not isinstance(event, Mapping):
            return
        event_name = event.get("event")
        payload = event.get("data") if isinstance(event.get("data"), Mapping) else {}
        frame = event.get("frame")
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
            envelope = {
                "notice": "game_event",
                "target": client,
                "subscription": spec["name"],
                "event": event_name,
                "frame": frame,
                "data": deepcopy(payload),
                "interrupt": bool(event.get("interrupt")),
            }
            self._notify(client, envelope)
