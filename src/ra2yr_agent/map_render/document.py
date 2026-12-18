"""Structured RA2/YR map document parsing.

The document keeps the lossless INI layer and turns the packed terrain,
overlay, waypoint and preplaced-object sections into typed records.  It does
not require the game to be running and does not render images.
"""

from __future__ import annotations

import base64
import binascii
import struct
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .ini import IniDocument, IniEntry, parse_ini
from .model import MapObject
from .packed import PackedError, decode_format5_lzo, decode_format80_lcw


class MapParseError(ValueError):
    """A map section is malformed or outside the supported format."""


#: The engine stores overlay indices in a fixed 512 x 512 grid.
OVERLAY_GRID = 512
#: Number of bytes in one IsoMapPack5 tile record.
TILE_RECORD_SIZE = 11
#: Number of cell fields in the fixed overlay buffer.
OVERLAY_CELLS = OVERLAY_GRID * OVERLAY_GRID


@dataclass(frozen=True)
class IsoTile:
    x: int
    y: int
    tile_index: int
    tile_sub_index: int
    level: int
    ice_growth: int

    @property
    def tile_index_low(self) -> int:
        return self.tile_index & 0xFFFF

    @property
    def tile_index_high(self) -> int:
        return (self.tile_index >> 16) & 0xFFFF


@dataclass(frozen=True)
class MapDocument:
    """Typed contents of one unpacked `.map`/`.yrm` text map."""

    ini: IniDocument
    name: str | None
    theater: str | None
    width: int
    height: int
    grid_width: int
    grid_height: int
    new_ini_format: int | None
    min_players: int | None
    max_players: int | None
    tiles: tuple[IsoTile, ...]
    overlay_types: bytes | None
    overlay_data: bytes | None
    structures: tuple[MapObject, ...]
    units: tuple[MapObject, ...]
    infantry: tuple[MapObject, ...]
    aircraft: tuple[MapObject, ...]
    terrain: tuple[MapObject, ...]
    waypoints: Mapping[int, tuple[int, int]] = field(default_factory=dict)
    houses: Mapping[int, str] = field(default_factory=dict)
    starting_point_count: int = 0

    @property
    def objects(self) -> tuple[MapObject, ...]:
        return (self.structures + self.units + self.infantry
                + self.aircraft + self.terrain)

    @property
    def overlay_type_width(self) -> int:
        return 2 if self.new_ini_format is not None and self.new_ini_format >= 5 else 1

    def overlay_type_at(self, x: int, y: int) -> int | None:
        """The raw overlay type index for a cell, or None when absent."""
        if self.overlay_types is None:
            return None
        if not (0 <= x < OVERLAY_GRID and 0 <= y < OVERLAY_GRID):
            return None
        width = self.overlay_type_width
        offset = (x + OVERLAY_GRID * y) * width
        if offset + width > len(self.overlay_types):
            return None
        if width == 2:
            value = int.from_bytes(self.overlay_types[offset:offset + 2], "little")
            return None if value == 0xFFFF else value
        value = self.overlay_types[offset]
        return None if value == 255 else value

    def overlay_data_at(self, x: int, y: int) -> int | None:
        if self.overlay_data is None:
            return None
        if not (0 <= x < OVERLAY_GRID and 0 <= y < OVERLAY_GRID):
            return None
        offset = x + OVERLAY_GRID * y
        if offset >= len(self.overlay_data):
            return None
        return self.overlay_data[offset]


_OBJECT_SCHEMAS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "structures": ("building", (
        ("owner", "text"), ("type_name", "text"), ("health", "int"),
        ("x", "int"), ("y", "int"), ("facing", "int"), ("tag", "opt_text"),
        ("ai_sellable", "int"), ("ai_rebuildable", "int"),
        ("powered_on", "int"), ("upgrades", "int"), ("spotlight", "int"),
        ("upgrade_1", "opt_text"), ("upgrade_2", "opt_text"),
        ("upgrade_3", "opt_text"), ("ai_repairable", "int"), ("nominal", "int"),
    )),
    "units": ("unit", (
        ("owner", "text"), ("type_name", "text"), ("health", "int"),
        ("x", "int"), ("y", "int"), ("facing", "int"), ("mission", "opt_text"),
        ("tag", "opt_text"), ("veterancy", "int"), ("group", "int"),
        ("high", "int"), ("follows_index", "int"),
        ("autocreate_no_recruitable", "int"),
        ("autocreate_yes_recruitable", "int"),
    )),
    "infantry": ("unit", (
        ("owner", "text"), ("type_name", "text"), ("health", "int"),
        ("x", "int"), ("y", "int"), ("sub_cell", "int"), ("mission", "opt_text"),
        ("facing", "int"), ("tag", "opt_text"), ("veterancy", "int"),
        ("group", "int"), ("high", "int"),
        ("autocreate_no_recruitable", "int"),
        ("autocreate_yes_recruitable", "int"),
    )),
    "aircraft": ("unit", (
        ("owner", "text"), ("type_name", "text"), ("health", "int"),
        ("x", "int"), ("y", "int"), ("facing", "int"), ("mission", "opt_text"),
        ("tag", "opt_text"), ("veterancy", "int"), ("group", "int"),
        ("autocreate_no_recruitable", "int"),
        ("autocreate_yes_recruitable", "int"),
    )),
}


def _last_value(ini: IniDocument, section: str, key: str) -> str | None:
    value = None
    lowered = key.lower()
    for item in ini.named(section):
        for entry in item.entries:
            if entry.key.lower() == lowered:
                value = entry.value
    return value


def _integer(value: object, *, default: int | None = None) -> int | None:
    if value is None:
        return default
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if not isinstance(value, str):
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _map_size(ini: IniDocument) -> tuple[int, int]:
    size = _last_value(ini, "map", "size")
    if size is not None:
        pieces = [piece.strip() for piece in size.split(",")]
        if len(pieces) >= 4:
            width = _integer(pieces[2])
            height = _integer(pieces[3])
            if width is not None and height is not None and width > 0 and height > 0:
                return width, height
    width = _integer(_last_value(ini, "header", "width"))
    height = _integer(_last_value(ini, "header", "height"))
    if width is not None and height is not None and width > 0 and height > 0:
        return width, height
    return 0, 0


def _packed_bytes(ini: IniDocument, section: str) -> bytes | None:
    entries: list[IniEntry] = []
    for item in ini.named(section):
        entries.extend(item.entries)
    if not entries:
        return None
    numeric: list[tuple[int, IniEntry]] = []
    for entry in entries:
        try:
            key = int(entry.key.strip())
        except ValueError as error:
            raise MapParseError(
                f"[{section}] has a non-numeric chunk key: {entry.key!r}") from error
        numeric.append((key, entry))
    numeric.sort(key=lambda item: (item[0], item[1].line))
    encoded = "".join(item[1].value.strip() for item in numeric)
    if not encoded:
        return b""
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise MapParseError(f"[{section}] is not valid base64: {error}") from error


def _parse_tiles(ini: IniDocument, width: int, height: int,
                 grid_width: int, grid_height: int) -> tuple[IsoTile, ...]:
    packed = _packed_bytes(ini, "isomappack5")
    if packed is None:
        return ()
    expected = ((2 * width - 1) * height * TILE_RECORD_SIZE
                if width > 0 and height > 0 else None)
    maximum = expected + 4 if expected is not None else 64 * 1024 * 1024
    try:
        raw = decode_format5_lzo(packed, max_output=maximum)
    except PackedError as error:
        raise MapParseError(f"[IsoMapPack5] cannot be decoded: {error}") from error
    if expected is not None and len(raw) > expected + 4:
        raise MapParseError(
            "[IsoMapPack5] has more terrain records than the map dimensions allow")
    if len(raw) % TILE_RECORD_SIZE == 4 and raw[-4:] == b"\0\0\0\0":
        raw = raw[:-4]
    if len(raw) % TILE_RECORD_SIZE:
        raise MapParseError(
            "[IsoMapPack5] decompressed length is not a multiple of 11 bytes")
    tiles: list[IsoTile] = []
    for offset in range(0, len(raw), TILE_RECORD_SIZE):
        x, y, tile_index, sub_index, level, ice = struct.unpack_from(
            "<hhI3B", raw, offset)
        if not (0 <= x < grid_width and 0 <= y < grid_height):
            raise MapParseError(
                f"[IsoMapPack5] record at ({x}, {y}) is outside the cell grid")
        tiles.append(IsoTile(x=x, y=y, tile_index=tile_index,
                             tile_sub_index=sub_index, level=level,
                             ice_growth=ice))
    return tuple(tiles)


def _parse_overlays(ini: IniDocument, new_ini_format: int | None
                    ) -> tuple[bytes | None, bytes | None]:
    type_packed = _packed_bytes(ini, "overlaypack")
    data_packed = _packed_bytes(ini, "overlaydatapack")
    type_width = 2 if new_ini_format is not None and new_ini_format >= 5 else 1
    type_expected = OVERLAY_CELLS * type_width
    data_expected = OVERLAY_CELLS
    types = None
    data = None
    try:
        if type_packed is not None:
            types = decode_format80_lcw(
                type_packed, max_output=type_expected)
            if len(types) != type_expected:
                raise MapParseError(
                    f"[OverlayPack] decoded to {len(types)} bytes; "
                    f"expected {type_expected}")
        if data_packed is not None:
            data = decode_format80_lcw(
                data_packed, max_output=data_expected)
            if len(data) != data_expected:
                raise MapParseError(
                    f"[OverlayDataPack] decoded to {len(data)} bytes; "
                    f"expected {data_expected}")
    except PackedError as error:
        raise MapParseError(f"overlay section cannot be decoded: {error}") from error
    return types, data


def _text(value: str) -> str:
    return value.strip()


def _optional_text(value: str) -> str | None:
    text = value.strip()
    if not text or text.lower() in ("none", "<none>"):
        return None
    return text


def _field_value(kind: str, raw: str) -> Any:
    text = raw.strip()
    if kind == "text":
        return _text(text)
    if kind == "opt_text":
        return _optional_text(text)
    if kind == "int":
        if not text:
            return None
        try:
            return int(text)
        except ValueError:
            return text
    raise ValueError(f"unknown object field type: {kind}")


def _objects_from_section(ini: IniDocument, section: str,
                          grid_width: int, grid_height: int) -> tuple[MapObject, ...]:
    if section not in _OBJECT_SCHEMAS:
        return ()
    kind, schema = _OBJECT_SCHEMAS[section]
    objects: list[MapObject] = []
    for item in ini.named(section):
        for entry in item.entries:
            pieces = [piece.strip() for piece in entry.value.split(",")]
            if len(pieces) < len(schema):
                continue
            fields: dict[str, Any] = {
                "section": section,
                "raw_fields": list(pieces),
            }
            map_index = _integer(entry.key)
            if map_index is not None:
                fields["map_index"] = map_index
            for (name, field_type), raw in zip(schema, pieces):
                fields[name] = _field_value(field_type, raw)
            x, y = fields.get("x"), fields.get("y")
            if not isinstance(x, int) or not isinstance(y, int):
                continue
            if not (0 <= x < grid_width and 0 <= y < grid_height):
                continue
            owner = fields.get("owner")
            type_name = fields.get("type_name")
            objects.append(MapObject(
                id=map_index, kind=kind, x=x, y=y, cells=((x, y),),
                type_name=type_name if isinstance(type_name, str) else None,
                owner_house_id=None, is_mine=False, visible=True,
                center=(x, y), full_cells=((x, y),), fields=fields,
            ))
    return tuple(objects)


def _terrain_objects(ini: IniDocument, new_ini_format: int | None,
                     grid_width: int, grid_height: int) -> tuple[MapObject, ...]:
    objects: list[MapObject] = []
    for item in ini.named("terrain"):
        for entry in item.entries:
            packed = _integer(entry.key)
            type_name = entry.value.strip()
            if packed is None or not type_name:
                continue
            y, x = divmod(packed, 1000 if new_ini_format is None
                           or new_ini_format >= 4 else 128)
            if not (0 <= x < grid_width and 0 <= y < grid_height):
                continue
            objects.append(MapObject(
                id=None, kind="terrain", x=x, y=y, cells=((x, y),),
                type_name=type_name, owner_house_id=None, is_mine=False,
                visible=True, center=(x, y), full_cells=((x, y),),
                fields={"section": "terrain", "type_name": type_name,
                        "x": x, "y": y},
            ))
    return tuple(objects)


def _waypoints(ini: IniDocument, new_ini_format: int | None
               ) -> dict[int, tuple[int, int]]:
    result: dict[int, tuple[int, int]] = {}
    divisor = 1000 if new_ini_format is None or new_ini_format >= 4 else 128
    for item in ini.named("waypoints"):
        for entry in item.entries:
            index = _integer(entry.key)
            packed = _integer(entry.value)
            if index is None or packed is None or index < 0 or packed < 0:
                continue
            y, x = divmod(packed, divisor)
            result[index] = (x, y)
    return result


def _starting_count(ini: IniDocument, waypoints: Mapping[int, tuple[int, int]]) -> int:
    declared = 0
    for section in ini.sections:
        for entry in section.entries:
            if entry.key.lower() == "numberstartingpoints":
                declared = _integer(entry.value, default=0) or 0
    if declared <= 0 and waypoints:
        declared = max(waypoints) + 1
    return min(declared, 8)


def _houses(ini: IniDocument) -> dict[int, str]:
    result: dict[int, str] = {}
    for item in ini.named("houses"):
        for entry in item.entries:
            index = _integer(entry.key)
            if index is not None:
                result[index] = entry.value.strip()
    return result


def parse_map_document(raw: bytes, *, encoding: str | None = None) -> MapDocument:
    """Parse one unpacked RA2/YR map without game assets or a running game."""
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    ini = parse_ini(bytes(raw), encoding=encoding)
    width, height = _map_size(ini)
    grid_width = width + height if width > 0 and height > 0 else 0
    grid_height = grid_width
    basic_name = _last_value(ini, "basic", "name")
    theater = _last_value(ini, "map", "theater")
    new_ini_format = _integer(_last_value(ini, "basic", "newiniformat"))
    tiles = _parse_tiles(ini, width, height, grid_width, grid_height)
    overlay_types, overlay_data = _parse_overlays(ini, new_ini_format)
    objects = {
        section: _objects_from_section(ini, section, grid_width, grid_height)
        for section in _OBJECT_SCHEMAS
    }
    terrain = _terrain_objects(ini, new_ini_format, grid_width, grid_height)
    waypoints = _waypoints(ini, new_ini_format)
    return MapDocument(
        ini=ini,
        name=basic_name or None,
        theater=theater or None,
        width=width,
        height=height,
        grid_width=grid_width,
        grid_height=grid_height,
        new_ini_format=new_ini_format,
        min_players=_integer(_last_value(ini, "basic", "minplayer")),
        max_players=_integer(_last_value(ini, "basic", "maxplayer")),
        tiles=tiles,
        overlay_types=overlay_types,
        overlay_data=overlay_data,
        structures=objects["structures"],
        units=objects["units"],
        infantry=objects["infantry"],
        aircraft=objects["aircraft"],
        terrain=terrain,
        waypoints=waypoints,
        houses=_houses(ini),
        starting_point_count=_starting_count(ini, waypoints),
    )
