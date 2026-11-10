"""Per-seat Action instances and the host surface EnginePort delegates to."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

#: Default number of terminal instances kept per seat for ``list``/``get``.
DEFAULT_KEEP_FINISHED = 32

STATES = ("pending", "running", "cancelling", "succeeded", "failed", "cancelled")
TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


class ActionHostUnavailable(RuntimeError):
    """No Action runtime is attached to this EnginePort."""


@dataclass
class ActionInstance:
    """One dispatch of one Action; the unit the model and other Actions see."""

    id: str
    action_id: str
    trigger: str
    parent: str | None = None
    mode: str = "async"
    state: str = "pending"
    started_frame: int | None = None
    started_at: float = field(default_factory=time.time)
    ended_frame: int | None = None
    ended_at: float | None = None
    result: Any = None
    error: str | None = None

    @classmethod
    def new(cls, action_id: str, trigger: str, parent: str | None = None,
            mode: str = "async") -> "ActionInstance":
        return cls(id=f"act-{uuid.uuid4().hex[:12]}", action_id=action_id,
                   trigger=trigger, parent=parent, mode=mode)

    def to_dict(self) -> dict[str, Any]:
        return {
            "instance": self.id,
            "action_id": self.action_id,
            "trigger": self.trigger,
            "parent": self.parent,
            "state": self.state,
            "started_frame": self.started_frame,
            "started_at": self.started_at,
            "ended_frame": self.ended_frame,
            "ended_at": self.ended_at,
            "result": self.result,
            "error": self.error,
        }


def summarize(value: Any, limit: int = 2000) -> Any:
    """Keep a small JSON-friendly summary; never retain coroutines or ports."""
    if value is None or isinstance(value, (bool, int, float, str)):
        text = value if not isinstance(value, str) else value[:limit]
        return text
    if isinstance(value, dict):
        try:
            import json
            text = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = repr(value)
        return text if len(text) <= limit else text[:limit] + "..."
    if isinstance(value, (list, tuple)):
        return [summarize(item, limit // max(len(value), 1)) for item in value[:20]]
    return repr(value)[:limit]
