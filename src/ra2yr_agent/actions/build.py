"""Build Actions: what can be produced, and the commands that change production."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import Action, require


def _validate_produce(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    count = arguments.get("count", 1)
    require(not isinstance(count, bool) and isinstance(count, int) and 1 <= count <= 64,
            "count must be an integer from 1 to 64")


def _validate_place(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    for key in ("x", "y"):
        raw = arguments.get(key)
        if raw is not None:
            require(not isinstance(raw, bool) and isinstance(raw, int),
                    f"{key} must be an integer cell index")


def _validate_control(arguments: Mapping[str, Any]) -> None:
    count = arguments.get("count", 1)
    require(not isinstance(count, bool) and isinstance(count, int) and 1 <= count <= 64,
            "count must be an integer from 1 to 64")


ACTIONS = (
    Action(
        name="list_buildable",
        description=(
            "Ask the engine which types the current player can build right now. "
            "Verdicts come from the game's own CanBuild check, not from prerequisites alone; "
            "include_unavailable also reports unlocked-but-blocked types. "
            "line is the production line: different lines build in parallel, the same line "
            "queues one at a time."),
        input_schema={
            "type": "object",
            "properties": {
                "include_unavailable": {"type": "boolean", "default": False},
                "kind": {"oneOf": [{"enum": ["building", "unit", "infantry", "aircraft"]},
                                   {"type": "null"}]},
                "line": {"oneOf": [{"enum": ["structures", "defense", "infantry",
                                             "vehicles", "naval", "aircraft"]},
                                   {"type": "null"}]},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.list_buildable(**dict(arguments)),
    ),
    Action(
        name="produce",
        description=(
            "Queue production of one type for the current player and return once the engine "
            "accepted the order, not when the item finishes. Units queue behind whatever the "
            "line already builds; buildings are produced one at a time and must be placed "
            "before the line starts another. Use get_production_state to follow progress and "
            "list_buildable to discover the accepted types."),
        input_schema={
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.produce(**dict(arguments)),
        validate=_validate_produce,
    ),
    Action(
        name="place_building",
        description=(
            "Place a completed building on a legal cell. Without x and y the server searches "
            "outward from the centre of the player's base and lets the engine pick the first "
            "legal cell; with x and y it places at that cell index if the engine allows it. "
            "Only buildings waiting in get_production_state can be placed."),
        input_schema={
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "x": {"type": ["integer", "null"]},
                "y": {"type": ["integer", "null"]},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.place_building(**dict(arguments)),
        validate=_validate_place,
    ),
    Action(
        name="control_production",
        description=(
            "Change one production line of the current player. suspend and resume pause and "
            "unpause the line, cancel_current abandons the item being built, remove_queued "
            "drops count items of the given type from the queue. Returns the updated line."),
        input_schema={
            "type": "object",
            "required": ["action", "line"],
            "properties": {
                "action": {"enum": ["suspend", "resume", "cancel_current", "remove_queued"]},
                "line": {"enum": ["structures", "defense", "infantry",
                                  "vehicles", "naval", "aircraft"]},
                "type": {"type": ["string", "null"]},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.control_production(**dict(arguments)),
        validate=_validate_control,
    ),
)
