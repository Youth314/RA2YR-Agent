"""Text parsing for RA2/YR map files; no image or renderer dependencies."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .document import MapDocument, parse_map_document
from .ini import decode_map_text, parse_ini
from .model import (CAP_CELLS, CAP_MARKERS, CAP_OBJECTS, CAP_PREVIEW,
                    MapCell, MapMarker, MapObject, MapScene)


def map_text(map_bytes: bytes) -> str:
    """Decode map INI text; official maps may use UTF-8, GBK or legacy bytes."""
    return decode_map_text(map_bytes)


def map_sections(map_bytes: bytes) -> dict[str, list[tuple[str, str]]]:
    """Map sections with lower-case names and keys, preserving duplicate order."""
    return parse_ini(map_bytes).section_map()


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


def _cells_from_document(document: MapDocument) -> tuple[MapCell, ...]:
    """Build cells from tile records and non-empty overlay entries."""
    width, height = document.grid_width, document.grid_height
    if width <= 0 or height <= 0:
        return ()
    cells: dict[tuple[int, int], dict[str, object]] = {}
    for tile in document.tiles:
        cells[(tile.x, tile.y)] = {
            "tile_index": tile.tile_index,
            "tile_index_low": tile.tile_index_low,
            "tile_index_high": tile.tile_index_high,
            "tile_sub_index": tile.tile_sub_index,
            "level": tile.level,
            "ice_growth": tile.ice_growth,
        }
    if document.overlay_types is not None:
        limit_x = min(width, 512)
        limit_y = min(height, 512)
        for y in range(limit_y):
            for x in range(limit_x):
                overlay_type = document.overlay_type_at(x, y)
                if overlay_type is None:
                    continue
                fields = cells.setdefault((x, y), {})
                fields["overlay_type_index"] = overlay_type
                overlay_data = document.overlay_data_at(x, y)
                if overlay_data is not None:
                    fields["overlay_data"] = overlay_data
    result = []
    for (x, y), fields in sorted(cells.items(), key=lambda item: (item[0][1], item[0][0])):
        fields = {"x": x, "y": y, **fields}
        result.append(MapCell(
            x=x, y=y, land_type=None, shrouded=False, visible=True,
            fields=fields))
    return tuple(result)


def static_scene(facts: StaticMapFacts, *, has_preview: bool = False,
                 map_bytes: bytes | None = None) -> MapScene:
    """Build the verifiable static scene before the game reveals terrain.

    Positions come from the map document: starting waypoints use the
    Y*1000+X cell encoding, preplaced objects use their section coordinates,
    and cells carry the raw tile/overlay fields.  The default style only paints
    the semantic fields it understands; rules may use the rest.
    """
    width = facts.grid_width or facts.width
    height = facts.grid_height or facts.height
    capabilities = {CAP_PREVIEW} if has_preview else set()
    cells = ()
    objects = ()
    markers = ()
    if map_bytes is not None and width > 0 and height > 0:
        document = parse_map_document(map_bytes)
        cells = _cells_from_document(document)
        objects = tuple(document.objects)
        marker_list = []
        for index in range(document.starting_point_count):
            cell = document.waypoints.get(index)
            if cell is None:
                continue
            x, y = cell
            if 0 <= x < width and 0 <= y < height:
                marker_list.append(
                    MapMarker(x=x, y=y, kind="start", label=str(index)))
        markers = tuple(marker_list)
        if cells:
            capabilities.add(CAP_CELLS)
        if objects:
            capabilities.add(CAP_OBJECTS)
        if markers:
            capabilities.add(CAP_MARKERS)
    return MapScene(
        width=width,
        height=height,
        capabilities=frozenset(capabilities),
        cells=cells,
        objects=objects,
        markers=markers,
        source="static",
        map_sha256=facts.sha256,
    )
