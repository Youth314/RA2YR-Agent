"""Text parsing for RA2/YR map files; no image or renderer dependencies."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from .model import MapScene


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
    """Text metadata for one prepared map, without unverified placements."""

    name: str | None
    theater: str | None
    width: int
    height: int
    min_players: int | None
    max_players: int | None
    sha256: str


def static_map_facts(map_bytes: bytes) -> StaticMapFacts:
    if not isinstance(map_bytes, (bytes, bytearray)):
        raise TypeError("map bytes must be bytes-like")
    data = bytes(map_bytes)
    sections = map_sections(data)
    basic = dict(sections.get("basic", ()))
    map_section = dict(sections.get("map", ()))
    width, height = _map_dimensions(sections)
    return StaticMapFacts(
        name=basic.get("name") or None,
        theater=map_section.get("theater") or None,
        width=width,
        height=height,
        min_players=_integer(basic.get("minplayer")),
        max_players=_integer(basic.get("maxplayer")),
        sha256=hashlib.sha256(data).hexdigest(),
    )


def static_scene(facts: StaticMapFacts, *, has_preview: bool = False) -> MapScene:
    """Build the scene shell available before the game reveals exact terrain."""
    return MapScene(
        width=facts.width,
        height=facts.height,
        capabilities=frozenset({"preview"} if has_preview else ()),
        source="static",
        map_sha256=facts.sha256,
    )
