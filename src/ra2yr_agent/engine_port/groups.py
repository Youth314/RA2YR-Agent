"""Session-scoped named unit groups; the engine has no comparable storage."""

from __future__ import annotations

from collections.abc import Sequence

#: A group is a handle for repeated orders, not a snapshot of the engine.
MAX_GROUP_UNITS = 256
MAX_GROUP_NAME = 32


def validate_group_name(name: object) -> str:
    """Return the canonical name or explain why it cannot be a group handle."""
    if not isinstance(name, str):
        raise ValueError("group must be a string")
    text = name.strip()
    if not text:
        raise ValueError("group must not be empty")
    if len(text) > MAX_GROUP_NAME:
        raise ValueError(f"group must be at most {MAX_GROUP_NAME} characters")
    if any(character.isspace() or not character.isprintable() for character in text):
        raise ValueError("group must not contain whitespace or control characters")
    return text


class GroupRegistry:
    """Named unit IDs held per EnginePort; membership is validated on every use."""

    def __init__(self) -> None:
        self._groups: dict[str, tuple[int, ...]] = {}

    def set(self, name: object, unit_ids: Sequence[int]) -> tuple[int, ...]:
        key = validate_group_name(name)
        members = tuple(unit_ids)
        if len(members) > MAX_GROUP_UNITS:
            raise ValueError(f"a group holds at most {MAX_GROUP_UNITS} units")
        self._groups[key] = members
        return members

    def members(self, name: object) -> tuple[int, ...]:
        key = validate_group_name(name)
        if key not in self._groups:
            raise ValueError(f"unknown group: {key}")
        return self._groups[key]

    def clear(self, name: object) -> bool:
        return self._groups.pop(validate_group_name(name), None) is not None

    def items(self) -> list[tuple[str, tuple[int, ...]]]:
        return sorted(self._groups.items())
