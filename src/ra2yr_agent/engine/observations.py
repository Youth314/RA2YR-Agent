"""Shared coordinate conversion and cell-attached object lookup."""

from __future__ import annotations

from typing import Any

from .shroud import cell_visible as _shroud_visible


UNIT_TYPES = frozenset({1, 2, 15})  # UNIT, AIRCRAFT, INFANTRY


class QueryValidationError(ValueError):
    """An observation or query is invalid or not ready."""


def _cell_coordinate(value: int) -> int:
    # CoordStruct values use 256 leptons per map cell; C++ integer division
    # truncates toward zero, unlike Python's // for negative coordinates.
    return value // 256 if value >= 0 else -((-value) // 256)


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
