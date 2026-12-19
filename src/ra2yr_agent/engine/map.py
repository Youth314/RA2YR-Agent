"""Map cell queries: explored terrain and the fields one cell carries."""

from __future__ import annotations

from enum import IntEnum
from typing import Any

from .observations import QueryValidationError

#: Terrain codes as the engine reports them; names follow the engine enum.
class LandType(IntEnum):
    CLEAR = 0
    ROAD = 1
    WATER = 2
    ROCK = 3
    WALL = 4
    TIBERIUM = 5
    BEACH = 6
    ROUGH = 7
    ICE = 8
    RAILROAD = 9
    TUNNEL = 10
    WEEDS = 11


#: Cell fields a caller may request, besides the always-present coordinates.
MAP_FIELDS = frozenset({
    "land_type", "height", "level", "passability", "overlay_data",
    "overlay_type", "overlay_type_index", "tiberium_value",
    "tiberium_multiplier", "radiation_level",
    "wall_owner_index", "shrouded", "visible", "shroud_state",
})
#: Short row: what the player sees at a glance.
DEFAULT_MAP_FIELDS = ("land_type", "shrouded", "visible")
#: Fields every row carries regardless of the request. A shrouded row hides its
#: terrain, so the flag must travel with every row to explain the nulls.
MAP_IDENTITY = ("x", "y", "shrouded")
#: One query never returns more than this many cells.
MAX_MAP_CELLS = 1024
#: Longest side of one rectangular query.
MAX_MAP_AXIS = 64


def _coordinate(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer cell index")
    return value


def validate_map_area(x: Any, y: Any, width: Any, height: Any) -> tuple[int, int, int, int]:
    """Check the rectangle's shape before the game or the map is touched."""
    values = (_coordinate(x, "x"), _coordinate(y, "y"),
              _coordinate(width, "width"), _coordinate(height, "height"))
    origin_x, origin_y, span_x, span_y = values
    if not 1 <= span_x <= MAX_MAP_AXIS or not 1 <= span_y <= MAX_MAP_AXIS:
        raise ValueError(f"width and height must be from 1 to {MAX_MAP_AXIS}")
    if span_x * span_y > MAX_MAP_CELLS:
        raise ValueError(f"a map query returns at most {MAX_MAP_CELLS} cells")
    return values


def validate_map_fields(fields: Any) -> tuple[str, ...]:
    """Resolve the requested field list, rejecting names the map does not carry."""
    if fields is None:
        return DEFAULT_MAP_FIELDS
    if not isinstance(fields, (list, tuple)) or not fields:
        raise QueryValidationError("fields must be a nonempty sequence of map field names")
    requested = list(fields)
    if any(not isinstance(name, str) for name in requested):
        raise QueryValidationError("fields must contain map field names")
    if "*" in requested:
        if len(requested) != 1:
            raise QueryValidationError("fields may not mix '*' with other names")
        return tuple(sorted(MAP_FIELDS))
    unknown = set(requested) - MAP_FIELDS
    if unknown:
        raise QueryValidationError(
            "unknown map field(s): " + ", ".join(sorted(unknown)))
    return tuple(dict.fromkeys(requested))


def _overlay_type(cell: Any, overlay_types: Any) -> dict[str, Any] | None:
    """Name the overlay on one cell from the type catalog, when it is known."""
    index = getattr(cell, "overlay_type_index", None)
    if (overlay_types is None or isinstance(index, bool)
            or not isinstance(index, int) or index < 0):
        return None
    item = overlay_types.get(index)
    if item is None:
        return None
    return {"id": getattr(item, "id", None), "name": getattr(item, "name", None)}


def footprint_cells(map_data: Any, address: int) -> list[dict[str, int]]:
    """Cells whose engine object list names this object.

    The snapshot exports the first object of every cell; the engine attaches a
    building to each cell it occupies, so this is the building's footprint as
    the engine knows it, including the rotated/asymmetric cases.
    """
    width = int(map_data.width)
    cells: list[dict[str, int]] = []
    for index, cell in enumerate(map_data.cells):
        for item in getattr(cell, "objects", ()):
            if int(getattr(item, "pointer_self", 0)) == int(address):
                cells.append({"x": index % width, "y": index // width})
                break
    return cells


def project_map_cells(map_data: Any, *, x: int, y: int, width: int, height: int,
                      fields: tuple[str, ...],
                      overlay_types: Any = None) -> dict[str, Any]:
    """Copy the requested rectangle out of one map snapshot.

    A shrouded cell is terrain the player has not explored: it keeps its
    coordinate and the shrouded flag, and every other field is null rather than
    invented. ``visible`` is the inverse of the same raw ``Mapped`` bit and
    describes the ground cell itself, not where an elevated object is drawn.
    ``shroud_state`` stays a diagnostic counter. ``overlay_type`` resolves the
    raw overlay index through ``overlay_types`` when that catalog is supplied.
    """
    map_width, map_height = int(map_data.width), int(map_data.height)
    if x + width > map_width or y + height > map_height:
        raise ValueError("map query is outside the map")
    cells = []
    for row in range(y, y + height):
        for column in range(x, x + width):
            index = row * map_width + column
            if index >= len(map_data.cells):
                raise QueryValidationError("map snapshot does not cover the requested cells")
            cell = map_data.cells[index]
            shrouded = bool(cell.shrouded)
            entry: dict[str, Any] = {"x": column, "y": row, "shrouded": shrouded}
            for name in fields:
                if name == "shrouded":
                    continue
                if name == "visible":
                    entry[name] = not shrouded
                    continue
                if name == "shroud_state":
                    entry[name] = getattr(cell, "shroud_state", None)
                    continue
                if shrouded:
                    entry[name] = None
                elif name == "land_type":
                    entry[name] = LandType(cell.land_type) if cell.land_type in LandType._value2member_map_ else None
                elif name == "overlay_type":
                    entry[name] = _overlay_type(cell, overlay_types)
                else:
                    entry[name] = getattr(cell, name, None)
            cells.append(entry)
    return {"map": {"width": map_width, "height": map_height},
            "x": x, "y": y, "width": width, "height": height,
            "returned": len(cells), "cells": cells}
