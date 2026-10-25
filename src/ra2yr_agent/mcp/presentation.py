"""JSON-facing rendering: enums keep both their integer and their name."""

from __future__ import annotations

from enum import IntEnum
from typing import Any


def readable_value(value: Any) -> Any:
    """Convert IntEnums into ``{"value": n, "name": "..."}`` recursively."""
    if isinstance(value, IntEnum):
        return {"value": int(value), "name": value.name}
    if isinstance(value, dict):
        return {key: readable_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [readable_value(item) for item in value]
    return value
