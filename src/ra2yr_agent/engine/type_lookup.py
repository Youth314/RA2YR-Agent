"""One lookup vocabulary for type IDs, display names and localized names.

The engine exposes a type's rules ID and English display name; units add the
project's Chinese label. Callers should not have to know which spelling a
particular response carries, so this module matches them in a fixed order.

Rules IDs win over display names, exact spellings win over case-insensitive
ones, and Chinese labels are only considered when the caller asks for them.
A Chinese label can legitimately name more than one type, so query filters
return every match while production lookups must resolve to one entry.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

TYPE_ID = "type_id"
TYPE_NAME = "type_name"
TYPE_NAME_ZH = "type_name_zh"


def _text(value: Any) -> str | None:
    """Return a stripped nonempty string, or None for another value."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def select_type_indices(
    rows: Sequence[Mapping[str, Any]], query: str, *,
    fields: Sequence[str] = (TYPE_ID, TYPE_NAME),
) -> list[int]:
    """Return indices of rows matching ``query`` at the strongest tier.

    Exact matches are tried field by field in ``fields`` order, then
    case-insensitive matches in the same order. Returning only the strongest
    nonempty tier keeps a rules ID from also matching another type's display
    name. ``query`` must be a nonempty string.
    """
    needle = _text(query)
    if needle is None:
        raise ValueError("type must be a nonempty string")
    folded = needle.casefold()
    for exact in (True, False):
        for field in fields:
            matches = []
            for index, row in enumerate(rows):
                value = _text(row.get(field))
                if value is None:
                    continue
                if (value == needle) if exact else (value.casefold() == folded):
                    matches.append(index)
            if matches:
                return matches
    return []


def select_type(
    rows: Sequence[Mapping[str, Any]], query: str, *,
    fields: Sequence[str] = (TYPE_ID, TYPE_NAME),
) -> list[Mapping[str, Any]]:
    """Return the rows matching ``query`` at the strongest tier."""
    return [rows[index] for index in select_type_indices(rows, query, fields=fields)]
