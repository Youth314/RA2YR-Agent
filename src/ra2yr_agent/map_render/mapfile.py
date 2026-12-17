"""Text parsing for RA2/YR map files; no image or renderer dependencies."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .model import (CAP_MARKERS, CAP_OBJECTS, CAP_PREVIEW, MapMarker,
                    MapObject, MapScene)


def map_text(map_bytes: bytes) -> str:
    """Decode map INI text; official maps may use UTF-8, GBK or legacy bytes."""
    for encoding in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return map_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return map_bytes.decode("latin-1", errors="replace")


def map_sections(map_bytes: bytes) -> dict[str, list[tuple[str, str]]]:
    """Map sections with lower-case names and keys, preserving duplicate order."""
    sections: dict[str, list[tuple[str, str]]] = {}
    section = None
    for raw in map_text(map_bytes).splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if section is None or "=" not in line:
            continue
        key, _, value = line.partition("=")
        sections.setdefault(section, []).append((key.strip().lower(), value.strip()))
    return sections


def _integer(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    try:
        number = int(value.strip())
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _map_dimensions(sections: dict[str, list[tuple[str, str]]]) -> tuple[int, int]:
    map_section = dict(sections.get("map", ()))
    size = map_section.get("size", "")
    pieces = [piece.strip() for piece in size.split(",")]
    if len(pieces) >= 4:
        width, height = _integer(pieces[2]), _integer(pieces[3])
        if width and height:
            return width, height
    header = dict(sections.get("header", ()))
    width, height = _integer(header.get("width")), _integer(header.get("height"))
    if width and height:
        return width, height
    return 0, 0


@dataclass(frozen=True)
class StaticMapFacts:
    """Text metadata for one prepared map; placements are parsed separately."""

    name: str | None
    theater: str | None
    width: int
    height: int
    min_players: int | None
    max_players: int | None
    sha256: str
    #: Engine cell grid side. RA2/YR projects a W x H map into a
    #: (W + H) x (W + H) isometric cell grid; the game's map_data uses it.
    grid_width: int = 0
    grid_height: int = 0


def static_map_facts(map_bytes: bytes) -> StaticMapFacts:
    if not isinstance(map_bytes, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    data = bytes(map_bytes)
    sections = map_sections(data)
    basic = dict(sections.get("basic", ()))
    map_section = dict(sections.get("map", ()))
    width, height = _map_dimensions(sections)
    grid = width + height if width and height else 0
    return StaticMapFacts(
        name=basic.get("name") or None,
        theater=map_section.get("theater") or None,
        width=width,
        height=height,
        min_players=_integer(basic.get("minplayer")),
        max_players=_integer(basic.get("maxplayer")),
        sha256=hashlib.sha256(data).hexdigest(),
        grid_width=grid,
        grid_height=grid,
    )


def _waypoint_cells(sections) -> dict[int, tuple[int, int]]:
    """Decode [Waypoints] values: Y * 1000 + X in engine cell coordinates."""
    result = {}
    for key, value in sections.get("waypoints", ()):
        try:
            index = int(key)
            packed = int(value)
        except (TypeError, ValueError):
            continue
        if index < 0 or packed < 0:
            continue
        y, x = divmod(packed, 1000)
        result[index] = (x, y)
    return result


def _starting_waypoints(sections, width: int, height: int):
    waypoints = _waypoint_cells(sections)
    declared = 0
    for pairs in sections.values():
        for key, value in pairs:
            if key == "numberstartingpoints":
                declared = _integer(value) or 0
    if declared <= 0 and waypoints:
        declared = max(waypoints) + 1
    declared = min(declared, 8)
    markers = []
    for index in range(declared):
        cell = waypoints.get(index)
        if cell is None:
            continue
        x, y = cell
        if 0 <= x < width and 0 <= y < height:
            markers.append(MapMarker(x=x, y=y, kind="start", label=str(index)))
    return tuple(markers)


def _structures(sections, width: int, height: int):
    objects = []
    for _key, value in sections.get("structures", ()):
        parts = [part.strip() for part in value.split(",")]
        if len(parts) < 5:
            continue
        _owner, type_name, _health, x_text, y_text = parts[:5]
        try:
            x, y = int(x_text), int(y_text)
        except ValueError:
            continue
        if not (0 <= x < width and 0 <= y < height):
            continue
        objects.append(MapObject(
            id=None, kind="building", x=x, y=y, cells=((x, y),),
            type_name=type_name or None, owner_house_id=None,
            is_mine=False, visible=True))
    return tuple(objects)


def static_scene(facts: StaticMapFacts, *, has_preview: bool = False,
                 map_bytes: bytes | None = None) -> MapScene:
    """Build the verifiable static scene before the game reveals terrain.

    Positions come only from the map's text sections: starting waypoints use
    the Y*1000+X cell encoding, and [Structures] fields 4/5 are engine cells.
    """
    width = facts.grid_width or facts.width
    height = facts.grid_height or facts.height
    capabilities = {CAP_PREVIEW} if has_preview else set()
    markers = ()
    objects = ()
    if map_bytes is not None and width > 0 and height > 0:
        sections = map_sections(map_bytes)
        markers = _starting_waypoints(sections, width, height)
        objects = _structures(sections, width, height)
        if markers:
            capabilities.add(CAP_MARKERS)
        if objects:
            capabilities.add(CAP_OBJECTS)
    return MapScene(
        width=width,
        height=height,
        capabilities=frozenset(capabilities),
        objects=objects,
        markers=markers,
        source="static",
        map_sha256=facts.sha256,
    )
