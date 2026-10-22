"""Readable projection of the engine's buildable-type query."""

from __future__ import annotations

from typing import Any

#: AbstractType values of the four tech-tree arrays the query walks.
KIND_BY_TYPE = {7: "building", 40: "unit", 16: "infantry", 3: "aircraft"}
KINDS = tuple(dict.fromkeys(KIND_BY_TYPE.values()))

#: Production lines reported by the engine. Different lines progress in
#: parallel; one line queues its items one at a time.
LINE_NAMES = {
    1: "structures",
    2: "defense",
    3: "infantry",
    4: "vehicles",
    5: "naval",
    6: "aircraft",
}
LINES = tuple(LINE_NAMES.values())
#: Display order: the sidebar order of the lines, not alphabetical.
LINE_ORDER = {name: index for index, name in enumerate(LINES)}


def project_buildable(
    response: Any, *, kind: str | None = None, line: str | None = None,
) -> dict[str, Any]:
    """Turn a ListBuildable response into JSON-facing rows.

    The verdicts come from the engine, so `available` matches what the game
    would allow rather than a client-side prerequisite guess.
    """
    items = []
    for entry in response.entries:
        entry_kind = KIND_BY_TYPE.get(int(entry.type), "unknown")
        if kind is not None and entry_kind != kind:
            continue
        entry_line = LINE_NAMES.get(int(entry.line), "unknown")
        if line is not None and entry_line != line:
            continue
        items.append({
            "type_id": entry.id,
            "type_name": entry.name,
            "kind": entry_kind,
            "line": entry_line,
            "cost": int(entry.cost),
            "tech_level": int(entry.tech_level),
            "available": int(entry.can_build) > 0,
        })
    items.sort(key=lambda item: (LINE_ORDER.get(item["line"], len(LINES)),
                                 item["cost"], item["type_id"]))
    return {
        "house_unique_id": int(response.result_house_unique_id),
        "buildable": int(response.buildable_count),
        "returned": len(items),
        "items": items,
    }
