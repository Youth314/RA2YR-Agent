"""Adapter from one same-frame EnginePort render snapshot to MapScene."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .model import (CAP_CELLS, CAP_OBJECTS, MapCell, MapObject, MapScene)


LAND_NAMES = {
    0: "clear",
    1: "road",
    2: "water",
    3: "rock",
    4: "wall",
    5: "tiberium",
    6: "beach",
    7: "rough",
    8: "ice",
    9: "railroad",
    10: "tunnel",
    11: "weeds",
}


def _integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"map snapshot {name} must be an integer")
    return value


def scene_from_snapshot(snapshot: Mapping[str, Any], *,
                        map_sha256: str | None = None) -> MapScene:
    """Translate one snapshot dict without reading the game again."""
    if not isinstance(snapshot, Mapping):
        raise ValueError("map snapshot must be a mapping")
    map_facts = snapshot.get("map")
    if not isinstance(map_facts, Mapping):
        raise ValueError("map snapshot has no map dimensions")
    width = _integer(map_facts.get("width"), "width")
    height = _integer(map_facts.get("height"), "height")
    if width <= 0 or height <= 0:
        raise ValueError("map snapshot dimensions must be positive")
    frame = _integer(snapshot.get("frame"), "frame")
    if frame < 0:
        raise ValueError("map snapshot frame must be nonnegative")
    raw_cells = snapshot.get("cells")
    if not isinstance(raw_cells, (list, tuple)):
        raise ValueError("map snapshot cells must be a sequence")
    cells = []
    for row in raw_cells:
        if not isinstance(row, Mapping):
            raise ValueError("map snapshot cell must be a mapping")
        x = _integer(row.get("x"), "cell x")
        y = _integer(row.get("y"), "cell y")
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("map snapshot cell is outside the map")
        land = row.get("land_type")
        if land is not None:
            land = _integer(land, "land_type")
            land = LAND_NAMES.get(land, "unknown")
        cells.append(MapCell(
            x=x, y=y, land_type=land,
            shrouded=bool(row.get("shrouded", False)),
            visible=bool(row.get("visible", not row.get("shrouded", False))),
        ))
    raw_objects = snapshot.get("objects", ())
    if not isinstance(raw_objects, (list, tuple)):
        raise ValueError("map snapshot objects must be a sequence")
    objects = []
    for row in raw_objects:
        if not isinstance(row, Mapping) or row.get("visible") is False:
            continue
        kind = row.get("kind")
        if kind not in ("unit", "building"):
            continue
        raw_cells = row.get("cells")
        coords = []
        if isinstance(raw_cells, (list, tuple)):
            for item in raw_cells:
                if isinstance(item, Mapping):
                    coords.append((_integer(item.get("x"), "object cell x"),
                                   _integer(item.get("y"), "object cell y")))
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    coords.append((_integer(item[0], "object cell x"),
                                   _integer(item[1], "object cell y")))
                else:
                    raise ValueError("map snapshot object cell is invalid")
        if not coords:
            x = _integer(row.get("x"), "object x")
            y = _integer(row.get("y"), "object y")
            coords = [(x, y)]
        if any(not (0 <= x < width and 0 <= y < height) for x, y in coords):
            raise ValueError("map snapshot object is outside the map")
        owner = row.get("owner_house_id")
        if owner is not None:
            owner = _integer(owner, "owner_house_id")
        objects.append(MapObject(
            id=(None if row.get("id") is None else _integer(row.get("id"), "object id")),
            kind=str(kind), x=coords[0][0], y=coords[0][1], cells=tuple(coords),
            type_name=row.get("type_name") if isinstance(row.get("type_name"), str) else None,
            owner_house_id=owner, is_mine=bool(row.get("is_mine", False)), visible=True,
        ))
    return MapScene(
        width=width, height=height,
        capabilities=frozenset({CAP_CELLS, CAP_OBJECTS}),
        cells=tuple(cells), objects=tuple(objects), source="live", frame=frame,
        map_sha256=map_sha256,
    )
