"""Shared coordinate conversion and current-visibility checks."""

from __future__ import annotations

from typing import Any


UNIT_TYPES = frozenset({1, 2, 15})  # UNIT, AIRCRAFT, INFANTRY

#: Engine drawing state for a fully visible cell; other values are occluded or
#: an in-progress shroud animation frame.
VISIBLE = -1


class QueryValidationError(ValueError):
    """An observation or query is invalid or not ready."""


def _cell_coordinate(value: int) -> int:
    # CoordStruct values use 256 leptons per map cell; C++ integer division
    # truncates toward zero, unlike Python's // for negative coordinates.
    return value // 256 if value >= 0 else -((-value) // 256)


def cell_visible(cell: Any) -> bool | None:
    """Whether the local player can see this cell now, or None if unknown.

    Snapshots taken before the visibility field existed only carry the explored
    flag, so callers fall back to it for those.
    """
    visibility = getattr(cell, "visibility", None)
    if visibility is None:
        return None
    return visibility == VISIBLE


def _visible_cell(map_data: Any, x: int, y: int) -> tuple[int, int] | None:
    cell_x = _cell_coordinate(x)
    cell_y = _cell_coordinate(y)
    if cell_x < 0 or cell_y < 0 or cell_x >= map_data.width or cell_y >= map_data.height:
        return None
    index = cell_y * map_data.width + cell_x
    if index >= len(map_data.cells):
        return None
    cell = map_data.cells[index]
    visible = cell_visible(cell)
    if visible is None:
        # Older snapshots: the explored flag is all we have.
        if cell.shrouded:
            return None
    elif not visible:
        return None
    return cell_x, cell_y
