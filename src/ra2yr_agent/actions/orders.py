"""Order Actions: they dispatch to the game loop and never await outcomes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import Action, require


def unit_order_schema(actions: list[str], target_fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["action", *target_fields],
        "anyOf": [{"required": ["unit_ids"]}, {"required": ["group"]}],
        "properties": {
            "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                         "items": {"type": "integer", "minimum": 0}},
            "group": {"type": "string", "minLength": 1, "maxLength": 32},
            "action": {"enum": actions},
            **target_fields,
        },
        "additionalProperties": False,
    }


def validate_unit_selection(arguments: Mapping[str, Any]) -> None:
    """A batch comes either from explicit IDs or from a session group name."""
    has_ids = "unit_ids" in arguments
    has_group = "group" in arguments
    require(has_ids != has_group, "provide exactly one of unit_ids or group")


def unit_order_description(actions: list[str], target_fields: dict[str, Any]) -> str:
    target = (
        "x/y are map cell indices, not engine coordinates. " if "x" in target_fields else
        "target_id identifies a currently observed unit or building. " if "target_id" in target_fields
        else ("No target or destination is required. deploy uses the unit's native "
              "deployment action; unload leaves a transport; guard issues the same "
              "area-guard mission as the in-game guard command, so miners resume "
              "harvesting; scatter spreads the formation. ")
    )
    return (
        f"Issue {', '.join(actions)} orders to currently observed, locally owned units "
        f"using IDs from query_units. {target}"
        + ("capture and repair both use the engineer enter/capture mission; the game "
           "decides whether the target is repaired or captured. enter covers boarding a "
           "transport and garrisoning a building: it dispatches the action the game "
           "computes for that target, so the target type decides the effect."
           if "capture" in actions else "")
    )


ACTIONS = (
    Action(
        name="order_units_to_cell",
        description=(unit_order_description(["move", "attack_move"], {"x": {}, "y": {}})
                     + " action=attack_ground attacks the cell itself when there is no "
                       "object to target."),
        input_schema=unit_order_schema(["move", "attack_move", "attack_ground"], {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        }),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_cell(**dict(arguments)),
    ),
    Action(
        name="order_units_to_target",
        description=(unit_order_description(["attack", "capture", "repair", "enter"],
                                            {"target_id": {}})
                     + " action=guard protects a friendly target, matching the "
                       "protect cursor in the game."),
        input_schema=unit_order_schema(["attack", "capture", "repair", "enter", "guard"], {
            "target_id": {"type": "integer", "minimum": 0},
        }),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_target(**dict(arguments)),
    ),
    Action(
        name="order_units",
        description=unit_order_description(["stop", "deploy", "unload", "guard", "scatter"], {}),
        input_schema=unit_order_schema(["stop", "deploy", "unload", "guard", "scatter"], {}),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units(**dict(arguments)),
    ),
    Action(
        name="sell_buildings",
        description=(
            "Sell currently observed, locally owned buildings using IDs from "
            "query_buildings. The game decides whether each sale happens; the building "
            "disappears and credits arrive later."
        ),
        input_schema={
            "type": "object",
            "required": ["building_ids"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.sell_buildings(**dict(arguments)),
    ),
    Action(
        name="redeploy_building",
        description=(
            "Repack one deployed building and send it to a map cell, matching a click "
            "on open ground with that building selected. Only buildings that unpack "
            "into a unit work this way. The game queues the repack, so the new unit "
            "appears over the following frames; observe before ordering it around. "
            "Requires the game's MCV-repack option, which this runtime enables."
        ),
        input_schema={
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.redeploy_building(**dict(arguments)),
    ),
    Action(
        name="set_building_repair",
        description=(
            "Set the repair state of currently observed, locally owned buildings using "
            "IDs from query_buildings. Repair drains credits and heals over time."
        ),
        input_schema={
            "type": "object",
            "required": ["building_ids", "on"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
                "on": {"type": "boolean"},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.set_building_repair(**dict(arguments)),
    ),
    Action(
        name="set_primary_factory",
        description=(
            "Make one currently observed, locally owned building the primary factory "
            "of its production line, using an ID from query_buildings. The engine "
            "derives the line from the building type and rejects buildings that "
            "cannot lead one."
        ),
        input_schema={
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.set_primary_factory(**dict(arguments)),
    ),
    Action(
        name="set_rally_point",
        description=(
            "Move where one currently observed, locally owned factory sends newly "
            "produced units, using an ID from query_buildings and a map cell. The "
            "engine keeps no readable rally state, so confirm it by watching where "
            "the next unit goes."
        ),
        input_schema={
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.set_rally_point(**dict(arguments)),
    ),
    Action(
        name="unload_building",
        description=(
            "Order one currently observed, locally owned building to release its "
            "garrison, using an ID from query_buildings. Emptying a transport is "
            "order_units with action unload instead."
        ),
        input_schema={
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.unload_building(**dict(arguments)),
    ),
    Action(
        name="launch_superweapon",
        description=(
            "Fire one superweapon or support power of the current player at a map "
            "cell: nuclear or lightning strikes, Iron Curtain, and also "
            "the support powers such as paradrop, spy plane and force shield, which "
            "the engine classifies the same way. The type index comes from "
            "get_game_info's player superweapons; the target is a cell, never a unit "
            "or building. Whether it can fire is decided by the engine. A dispatched "
            "receipt is not effect confirmation. For types 3 and 4 use "
            "launch_chronosphere with both source and target cells instead."
        ),
        input_schema={
            "type": "object",
            "required": ["superweapon", "x", "y"],
            "properties": {
                "superweapon": {"type": "integer", "minimum": 0, "maximum": 11},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.launch_superweapon(**dict(arguments)),
    ),
    Action(
        name="launch_chronosphere",
        description=(
            "Dispatch the Chronosphere source and destination phases in one command. "
            "All four coordinates are map cell indices. Only local single-player "
            "matches are supported. Both cells and native stage dependencies are "
            "validated before selecting the source. The receipt confirms stage "
            "dispatch, not teleport success; verify units' positions afterward. "
            "A failure can leave a partial or unknown submission: never retry it "
            "automatically."
        ),
        input_schema={
            "type": "object",
            "required": ["source_x", "source_y", "target_x", "target_y"],
            "properties": {
                name: {"type": "integer", "minimum": 0, "maximum": 32767}
                for name in ("source_x", "source_y", "target_x", "target_y")
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.launch_chronosphere(**dict(arguments)),
    ),
    Action(
        name="set_group",
        description=(
            "Name a set of currently observed, locally owned units so the order tools "
            "can take group instead of repeating unit_ids. Groups exist only in this "
            "session: a restart or a new match leaves stale IDs behind, which the order "
            "tools then skip and report. Replaces any group of the same name."
        ),
        input_schema={
            "type": "object",
            "required": ["name", "unit_ids"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 32},
                "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                             "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.set_group(**dict(arguments)),
    ),
    Action(
        name="query_groups",
        description=(
            "List the session's groups with each member's current validity. A member "
            "becomes invalid when the unit is destroyed, leaves the map or is no longer "
            "observed; rebuild the group with set_group."
        ),
        input_schema={"type": "object", "properties": {},
                      "additionalProperties": False},
        invoke=lambda port, arguments: port.query_groups(**dict(arguments)),
    ),
    Action(
        name="clear_group",
        description=(
            "Forget a session group. Its units keep whatever orders they already have; "
            "clearing an unknown name is reported rather than treated as an error."
        ),
        input_schema={
            "type": "object",
            "required": ["name"],
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 32}},
            "additionalProperties": False,
        },
        invoke=lambda port, arguments: port.clear_group(**dict(arguments)),
    ),
)
