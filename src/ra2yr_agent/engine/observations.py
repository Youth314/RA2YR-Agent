"""Shared coordinate conversion and current-visibility checks."""

from __future__ import annotations

from typing import Any

from .shroud import cell_visible as _shroud_visible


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


def _cell_coordinates(map_data: Any, x: int, y: int) -> tuple[int, int] | None:
    """Convert a lepton coordinate to one map cell, if the snapshot covers it."""
    cell_x = _cell_coordinate(x)
    cell_y = _cell_coordinate(y)
    if cell_x < 0 or cell_y < 0 or cell_x >= map_data.width or cell_y >= map_data.height:
        return None
    index = cell_y * map_data.width + cell_x
    if index >= len(map_data.cells):
        return None
    return cell_x, cell_y


def _cell_is_visible(map_data: Any, cell: tuple[int, int]) -> bool | None:
    """Whether the map snapshot's cell was drawn for the local player.

    Older snapshots only carry the explored flag, so they fall back to it.
    """
    cell_x, cell_y = cell
    index = cell_y * map_data.width + cell_x
    if index >= len(map_data.cells):
        return None
    row = map_data.cells[index]
    visible = cell_visible(row)
    if visible is None:
        return not bool(row.shrouded)
    return visible


def visible_object_addresses(map_data: Any) -> set[int]:
    """Addresses attached to at least one currently visible map cell.

    The map snapshot exports the first object of each cell. Buildings are
    attached to every cell they occupy, so this recovers a building whose
    center cell is still shrouded but another footprint cell is drawn.
    """
    addresses: set[int] = set()
    width = int(map_data.width)
    for index, row in enumerate(map_data.cells):
        if not _shroud_visible(map_data, index % width, index // width):
            continue
        for item in getattr(row, "objects", ()):
            address = getattr(item, "pointer_self", 0)
            if address:
                addresses.add(address)
    return addresses
