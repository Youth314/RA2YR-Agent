"""Visibility clipping and restricted unit-query filtering."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


UNIT_TYPES = frozenset({1, 2, 15})  # UNIT, AIRCRAFT, INFANTRY
READ_FIELDS = frozenset(
    {
        "owner_id",
        "type_id",
        "type_name",
        "health",
        "x",
        "y",
        "z",
        "cell_x",
        "cell_y",
        "mission",
        "on_map",
        "in_limbo",
    }
)
FILTER_FIELDS = READ_FIELDS - {"x", "y", "z"}
OPERATORS = frozenset({"eq", "in"})


class QueryValidationError(ValueError):
    """A query is outside the supported, schema-whitelisted filter subset."""


def _cell_coordinate(value: int) -> int:
    # CoordStruct values use 256 leptons per map cell; C++ integer division
    # truncates toward zero, unlike Python's // for negative coordinates.
    return value // 256 if value >= 0 else -((-value) // 256)


def _visible_cell(map_data: Any, x: int, y: int) -> tuple[int, int] | None:
    cell_x = _cell_coordinate(x)
    cell_y = _cell_coordinate(y)
    if cell_x < 0 or cell_y < 0 or cell_x >= map_data.width or cell_y >= map_data.height:
        return None
    index = cell_y * map_data.width + cell_x
    if index >= len(map_data.cells):
        return None
    cell = map_data.cells[index]
    if cell.shrouded:
        return None
    return cell_x, cell_y


def _matches(row: Mapping[str, Any], filters: Sequence[Mapping[str, Any]]) -> bool:
    for condition in filters:
        field = condition["field"]
        operator = condition["op"]
        expected = condition["value"]
        actual = row[field]
        if operator == "eq":
            if actual != expected:
                return False
        elif operator == "in":
            if actual not in expected:
                return False
    return True


def _validate_query(
    owner_id: int | None,
    filters: Sequence[Mapping[str, Any]],
    fields: Sequence[str] | None,
    limit: int,
) -> tuple[tuple[str, ...], tuple[dict[str, Any], ...]]:
    if owner_id is not None and (
        isinstance(owner_id, bool) or not isinstance(owner_id, int) or owner_id < 0
    ):
        raise QueryValidationError("owner_id must be a nonnegative integer or null")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise QueryValidationError("limit must be an integer from 1 to 200")
    if fields is not None and (
        not isinstance(fields, Sequence) or isinstance(fields, (str, bytes))
    ):
        raise QueryValidationError("fields must be a list of field names")
    selected = tuple(fields) if fields is not None else tuple(sorted(READ_FIELDS))
    if not selected or any(not isinstance(field, str) for field in selected):
        raise QueryValidationError("fields must be a nonempty list of field names")
    if len(set(selected)) != len(selected):
        raise QueryValidationError("fields must not contain duplicates")
    unknown_fields = set(selected) - READ_FIELDS
    if unknown_fields:
        raise QueryValidationError(
            "unsupported projection field(s): " + ", ".join(sorted(unknown_fields))
        )
    if not isinstance(filters, Sequence) or isinstance(filters, (str, bytes)):
        raise QueryValidationError("filters must be a list")
    if len(filters) > 10:
        raise QueryValidationError("at most 10 filters are allowed")

    checked: list[dict[str, Any]] = []
    for item in filters:
        if not isinstance(item, Mapping) or set(item) != {"field", "op", "value"}:
            raise QueryValidationError("each filter must contain field, op, and value")
        field = item["field"]
        operator = item["op"]
        if not isinstance(field, str) or field not in FILTER_FIELDS:
            raise QueryValidationError(f"unsupported filter field: {field}")
        if not isinstance(operator, str) or operator not in OPERATORS:
            raise QueryValidationError(f"unsupported filter operator: {operator}")
        value = item["value"]
        if operator == "in":
            if not isinstance(value, list) or not value or len(value) > 50:
                raise QueryValidationError("in requires a nonempty list of at most 50 values")
            if any(isinstance(entry, (dict, list)) for entry in value):
                raise QueryValidationError("in values must be scalars")
        elif isinstance(value, (dict, list)):
            raise QueryValidationError("eq requires a scalar value")
        checked.append({"field": field, "op": operator, "value": value})
    return selected, tuple(checked)


def query_visible_units(
    state: Any,
    map_data: Any,
    *,
    owner_id: int | None = None,
    filters: Sequence[Mapping[str, Any]] = (),
    fields: Sequence[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Clip to explored cells, then apply owner/query filters and result cap."""
    selected, filters = _validate_query(owner_id, filters, fields, limit)
    if len(state.houses) == 0 or map_data.width == 0 or map_data.height == 0:
        raise QueryValidationError("game and map observation data are not ready")

    houses_by_pointer = {house.self: house for house in state.houses if house.self}
    type_names = {
        object_type.pointer_self: object_type.name
        for object_type in state.object_types
        if object_type.pointer_self
    }
    current_players = [house for house in state.houses if house.current_player]
    if len(current_players) != 1:
        raise QueryValidationError("current player house is not uniquely identified")
    current_player_id = current_players[0].array_index

    visible: list[dict[str, Any]] = []
    for obj in state.objects:
        if obj.object_type not in UNIT_TYPES or not obj.on_map or obj.in_limbo:
            continue
        if not obj.HasField("coordinates"):
            continue
        cell = _visible_cell(map_data, obj.coordinates.x, obj.coordinates.y)
        if cell is None:
            continue
        house = houses_by_pointer.get(obj.pointer_house)
        if house is None:
            continue
        row = {
            "owner_id": house.array_index,
            "type_id": int(obj.object_type),
            "type_name": type_names.get(obj.pointer_technotypeclass),
            "health": obj.health,
            "x": obj.coordinates.x,
            "y": obj.coordinates.y,
            "z": obj.coordinates.z,
            "cell_x": cell[0],
            "cell_y": cell[1],
            "mission": int(obj.current_mission),
            "on_map": obj.on_map,
            "in_limbo": obj.in_limbo,
        }
        if owner_id is not None and row["owner_id"] != owner_id:
            continue
        if not _matches(row, filters):
            continue
        visible.append({field: row[field] for field in selected})
        if len(visible) >= limit:
            break

    return {
        "frame": state.current_frame,
        "current_player_house_id": current_player_id,
        "units": visible,
        "returned": len(visible),
        "limit": limit,
    }
