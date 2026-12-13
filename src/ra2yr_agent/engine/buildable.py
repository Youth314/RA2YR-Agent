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

#: Fields a caller reads; the engine references stay inside the process.
READABLE_FIELDS = ("type_id", "type_name", "kind", "line", "cost", "tech_level",
                   "available")


def readable_entry(entry: Any) -> dict[str, Any]:
    """One buildable type, including the references later commands need."""
    return {
        "type_id": entry.id,
        "type_name": entry.name,
        "kind": KIND_BY_TYPE.get(int(entry.type), "unknown"),
        "line": LINE_NAMES.get(int(entry.line), "unknown"),
        "cost": int(entry.cost),
        "tech_level": int(entry.tech_level),
        "available": int(entry.can_build) > 0,
        "pointer_self": int(entry.pointer_self),
        "array_index": int(entry.array_index),
        "abstract_type": int(entry.type),
    }


def readable_entries(response: Any) -> list[dict[str, Any]]:
    """Every entry of one query, unsorted, with engine references."""
    return [readable_entry(entry) for entry in response.entries]


def project_buildable(
    response: Any, *, kind: str | None = None, line: str | None = None,
    fields: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Turn a ListBuildable response into JSON-facing rows.

    The verdicts come from the engine, so `available` matches what the game
    would allow rather than a client-side prerequisite guess.
    """
    items = []
    for item in readable_entries(response):
        if kind is not None and item["kind"] != kind:
            continue
        if line is not None and item["line"] != line:
            continue
        selected = READABLE_FIELDS
        if fields is not None and fields != ["*"]:
            selected = tuple(fields)
            unknown = set(selected) - set(READABLE_FIELDS)
            if unknown:
                raise ValueError(
                    "unknown buildable fields: " + ", ".join(sorted(unknown)))
        items.append((item, selected))
    items.sort(key=lambda pair: (LINE_ORDER.get(pair[0]["line"], len(LINES)),
                                 pair[0]["cost"], pair[0]["type_id"]))
    rows = [{name: item[name] for name in selected} for item, selected in items]
    return {
        "house_unique_id": int(response.result_house_unique_id),
        "buildable": int(response.buildable_count),
        "returned": len(rows),
        "items": rows,
    }
