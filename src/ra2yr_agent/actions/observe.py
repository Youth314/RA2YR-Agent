"""Read-only Actions: state, roster, pooled observations and production view."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.engine.map import (DEFAULT_MAP_FIELDS, MAP_FIELDS,
                                    validate_map_area, validate_map_fields)
from ra2yr_agent.engine.object_pool import BUILDING_FIELDS, UNIT_FIELDS, validate_query

from .base import Action, empty_object_schema, require


def query_schema(name: str, fields: frozenset[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "id": {"type": ["integer", "null"], "minimum": 0},
            "type_name": {"type": ["string", "null"], "minLength": 1},
            "owner": {"oneOf": [{"enum": ["self"]}, {"type": "integer", "minimum": 0},
                                {"type": "null"}]},
            "visible": {"type": ["boolean", "null"], "default": True},
            "fields": {
                "type": ["array", "null"], "uniqueItems": True,
                "items": {"type": "string", "enum": sorted(fields) + ["*"]},
            },
        },
        "additionalProperties": False,
    }


QUERY_DESCRIPTION = (
    "Check current frame and query pooled observations by ID, English type name, "
    "owner and visibility. Invisible records are last-seen, possibly destroyed; "
    "never hidden real-time data. Omitting fields returns a short default row; "
    "fields=['*'] returns every field, and naming fields also adds "
    "id/visible/observed_frame."
)


def _validate_query(kind: str):
    def check(arguments: Mapping[str, Any]) -> None:
        validate_query(arguments.get("id"), arguments.get("type_name"),
                       arguments.get("owner"), arguments.get("visible", True),
                       arguments.get("fields"), kind=kind)
    return check


def _invoke_query(method: str):
    def run(port: Any, arguments: Mapping[str, Any]) -> Any:
        return getattr(port, method)(**dict(arguments))
    return run


def _validate_refresh(arguments: Mapping[str, Any]) -> None:
    require(isinstance(arguments.get("force", False), bool), "force must be a boolean")


def _validate_map_query(arguments: Mapping[str, Any]) -> None:
    """Reject a bad rectangle or field list before the game is touched."""
    validate_map_area(arguments.get("x"), arguments.get("y"),
                      arguments.get("width", 1), arguments.get("height", 1))
    validate_map_fields(arguments.get("fields"))


ACTIONS = (
    Action(
        name="refresh_state",
        description=(
            "Probe game frame; refresh shared observations once per frame/roster, "
            "or force a refresh."),
        input_schema={
            "type": "object", "properties": {"force": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.refresh_state(**dict(arguments)),
        validate=_validate_refresh,
    ),
    Action(
        name="get_game_info",
        description=(
            "Read game stage/frame and public player roster, countries and defeat status. "
            "Unknown start positions are null."),
        input_schema=empty_object_schema(),
        invoke=lambda port, arguments: port.get_game_info(),
    ),
    Action(
        name="get_player_state",
        description=(
            "Read only the current player's identity, money and power, or player=null "
            "outside a game."),
        input_schema=empty_object_schema(),
        invoke=lambda port, arguments: port.get_player_state(),
    ),
    Action(
        name="query_units",
        description=QUERY_DESCRIPTION,
        input_schema=query_schema("query_units", UNIT_FIELDS),
        invoke=_invoke_query("query_units"),
        validate=_validate_query("units"),
    ),
    Action(
        name="query_buildings",
        description=QUERY_DESCRIPTION,
        input_schema=query_schema("query_buildings", BUILDING_FIELDS),
        invoke=_invoke_query("query_buildings"),
        validate=_validate_query("buildings"),
    ),
    Action(
        name="get_map_cells",
        description=(
            "Read one map rectangle as the local player sees it: a 1x1 request is a "
            "single cell. Defaults to land_type and shrouded; name other fields "
            "explicitly. Shrouded cells are unexplored, so they carry only their "
            "coordinate and the shrouded flag, never guessed terrain. passability is "
            "the engine's raw value, not a verdict about whether a unit can enter."
        ),
        input_schema={
            "type": "object",
            "required": ["x", "y"],
            "properties": {
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
                "width": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
                "height": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
                "fields": {
                    "type": ["array", "null"], "uniqueItems": True,
                    "items": {"type": "string", "enum": sorted(MAP_FIELDS) + ["*"]},
                },
            },
            "additionalProperties": False,
        },
        validate=_validate_map_query,
        invoke=lambda port, arguments: port.get_map_cells(**dict(arguments)),
    ),
    Action(
        name="get_production_state",
        description=(
            "Report the current player's six production lines in sidebar order. "
            "A line only has a factory while it is in use, so has_factory says whether the "
            "line is active right now; idle lines still appear with current=null. "
            "current is what the line is building, queue holds the items behind it, "
            "progress counts up to total, and ready_to_place marks a finished building "
            "that waits for place_building."),
        input_schema=empty_object_schema(),
        invoke=lambda port, arguments: port.get_production_state(),
    ),
)
