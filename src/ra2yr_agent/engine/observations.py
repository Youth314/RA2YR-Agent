"""Shared coordinate conversion and explored-cell visibility checks."""

from __future__ import annotations

from typing import Any


UNIT_TYPES = frozenset({1, 2, 15})  # UNIT, AIRCRAFT, INFANTRY


class QueryValidationError(ValueError):
    """An observation or query is invalid or not ready."""


def _cell_coordinate(value: int) -> int:
    # CoordStruct values use 256 leptons per map cell; C++ integer division
    # truncates toward zero, unlike Python's // for negative coordinates.
    return value // 256 if value >= 0 else -((-value) // 256)


def _visible_cell(map_data: Any, x: int, y: int) -> tuple[int, int] | None:
    cell_x = _cell_coordinate(x)
    cell_y = _cell_coordinate(y)
    if cell_x < 0 or cell_y < 0 or cell_x >= map_data.width or cell_y >= map_data.height:
        return None
    index = cell_y * map_data.width + cell_x
    if index >= len(map_data.cells):
        return None
    cell = map_data.cells[index]
    if cell.shrouded:
        return None
    return cell_x, cell_y
