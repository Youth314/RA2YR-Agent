"""Readable projection of the engine's buildable-type query."""

from __future__ import annotations

from typing import Any

#: AbstractType values of the four tech-tree arrays the query walks.
KIND_BY_TYPE = {7: "building", 40: "unit", 16: "infantry", 3: "aircraft"}
KINDS = tuple(dict.fromkeys(KIND_BY_TYPE.values()))


def project_buildable(response: Any, *, kind: str | None = None) -> dict[str, Any]:
    """Turn a ListBuildable response into JSON-facing rows.

    The verdicts come from the engine, so `available` matches what the game
    would allow rather than a client-side prerequisite guess.
    """
    items = []
    for entry in response.entries:
        entry_kind = KIND_BY_TYPE.get(int(entry.type), "unknown")
        if kind is not None and entry_kind != kind:
            continue
        items.append({
            "type_id": entry.id,
            "type_name": entry.name,
            "kind": entry_kind,
            "cost": int(entry.cost),
            "tech_level": int(entry.tech_level),
            "available": int(entry.can_build) > 0,
        })
    items.sort(key=lambda item: (item["kind"], item["cost"], item["type_id"]))
    return {
        "house_unique_id": int(response.result_house_unique_id),
        "buildable": int(response.buildable_count),
        "returned": len(items),
        "items": items,
    }
