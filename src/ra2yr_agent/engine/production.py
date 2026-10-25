"""Readable projection of the engine's six production lines.

The engine keeps one primary factory per line, so a factory belongs to a line
for the whole match. Its `line` field is set by the state parser from the
house's primary-factory pointers, which means idle lines are reported too.
"""

from __future__ import annotations

from typing import Any, Mapping

from .buildable import LINES, LINE_NAMES

#: `progress_timer` counts up to this value; the engine flags the item done.
PRODUCTION_STEPS = 54
#: Lines whose finished item waits for a placement before the line continues.
BUILDING_LINES = frozenset({"structures", "defense"})
#: AbstractType of a placed building in the observation snapshot.
BUILDING_OBJECT = 6
#: One place query may carry at most this many cells; the engine truncates.
MAX_PLACE_CELLS = 1024
#: Bytes per logical map cell; a cell centre sits half a cell past its origin.
CELL_SIZE = 256


def empty_line(name: str) -> dict[str, Any]:
    """One line with nothing in it; the shape stays stable across updates."""
    return {
        "line": name,
        "has_factory": False,
        "current": None,
        "queue": [],
        "ready_to_place": False,
        "on_hold": False,
        "paused": False,
    }


def _type_row(entry: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if entry is None:
        return None
    return {"type_id": entry.get("type_id"), "type_name": entry.get("type_name")}


def _item_entry(pointer: int, objects: Mapping[int, Any],
                catalog: Mapping[int, Any]) -> Mapping[str, Any] | None:
    obj = objects.get(pointer) if pointer else None
    if obj is None:
        return None
    return catalog.get(obj.pointer_technotypeclass)


def _queue_rows(pointers: Any, catalog: Mapping[int, Any]) -> list[dict[str, Any]]:
    """Collapse consecutive duplicates; the queue itself stays in engine order."""
    rows: list[dict[str, Any]] = []
    for pointer in pointers:
        entry = catalog.get(pointer)
        row = _type_row(entry)
        if row is not None and rows and rows[-1]["type_id"] == row["type_id"]:
            rows[-1]["count"] += 1
            continue
        rows.append({**(row or {"type_id": None, "type_name": None}), "count": 1})
    return rows


def project_production(factories: Any, objects: Mapping[int, Any],
                       catalog: Mapping[int, Any], *,
                       house_pointer: int) -> list[dict[str, Any]]:
    """Group one player's factories into the six lines, in sidebar order."""
    rows = {name: empty_line(name) for name in LINES}
    for factory in factories:
        if factory.owner != house_pointer:
            continue
        name = LINE_NAMES.get(int(factory.line))
        if name is None:
            continue
        row = rows[name]
        row["has_factory"] = True
        entry = _item_entry(factory.object, objects, catalog)
        if entry is not None:
            row["current"] = {
                "type_id": entry.get("type_id"),
                "type_name": entry.get("type_name"),
                "progress": int(factory.progress_timer),
                "total": PRODUCTION_STEPS,
            }
        row["queue"] = _queue_rows(factory.queued_objects, catalog)
        row["on_hold"] = bool(factory.on_hold)
        # The engine also suspends a finished item and an idle line, so only an
        # unfinished item in a suspended factory is a player pause.
        row["paused"] = bool(factory.is_suspended and entry is not None
                             and not factory.completed)
        row["ready_to_place"] = bool(
            name in BUILDING_LINES and factory.object and factory.completed)
    return [rows[name] for name in LINES]


def type_key(entry: Mapping[str, Any] | None) -> tuple[str, ...]:
    """Accepted spellings of one type: the INI id and the display name."""
    if entry is None:
        return ()
    return tuple(value.lower() for value in
                 (entry.get("type_id"), entry.get("type_name")) if value)


def find_type(items: Any, requested: str) -> Mapping[str, Any] | None:
    """Find the requested type by INI id or display name, case-insensitively."""
    if not isinstance(requested, str) or not requested.strip():
        raise ValueError("type must be a nonempty string")
    needle = requested.strip().lower()
    for item in items:
        if needle in type_key(item):
            return item
    return None


def base_cell(objects: Mapping[int, Any], *, house_pointer: int) -> tuple[int, int]:
    """Centre of the player's buildings, used as the placement anchor."""
    cells = [
        (obj.coordinates.x // CELL_SIZE, obj.coordinates.y // CELL_SIZE)
        for obj in objects.values()
        if obj.pointer_house == house_pointer
        and obj.object_type == BUILDING_OBJECT
        and getattr(obj, "on_map", True)
    ]
    if not cells:
        raise ValueError("no owned building to anchor the placement")
    return (round(sum(x for x, _ in cells) / len(cells)),
            round(sum(y for _, y in cells) / len(cells)))


def candidate_cells(center: tuple[int, int], *, radius: int = 10) -> list[tuple[int, int]]:
    """Square grid around the anchor, nearest first; the engine keeps the legal ones."""
    center_x, center_y = center
    cells = [(center_x + dx, center_y + dy)
             for dx in range(-radius, radius + 1)
             for dy in range(-radius, radius + 1)]
    cells.sort(key=lambda cell: (cell[0] - center_x) ** 2 + (cell[1] - center_y) ** 2)
    return cells[:MAX_PLACE_CELLS]
