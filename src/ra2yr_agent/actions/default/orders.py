"""Order Actions: they dispatch to the game loop and never await outcomes."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.prompts import tool_description, tool_input_schema

from ra2yr_agent.actions.base import Action, require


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


ACTIONS = (
    Action(
        name="order_units_to_cell",
        description=tool_description("order_units_to_cell"),
        input_schema=tool_input_schema("order_units_to_cell", unit_order_schema(["move", "attack_move", "attack_ground"], {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        })),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_cell(**dict(arguments)),
    ),
    Action(
        name="order_units_to_target",
        description=tool_description("order_units_to_target"),
        input_schema=tool_input_schema("order_units_to_target", unit_order_schema(["attack", "capture", "repair", "enter", "guard"], {
            "target_id": {"type": "integer", "minimum": 0},
        })),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units_to_target(**dict(arguments)),
    ),
    Action(
        name="order_units",
        description=tool_description("order_units"),
        input_schema=tool_input_schema("order_units", unit_order_schema(["stop", "deploy", "unload", "guard", "scatter"], {})),
        validate=validate_unit_selection,
        invoke=lambda port, arguments: port.order_units(**dict(arguments)),
    ),
    Action(
        name="sell_buildings",
        description=tool_description("sell_buildings"),
        input_schema=tool_input_schema("sell_buildings", {
            "type": "object",
            "required": ["building_ids"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.sell_buildings(**dict(arguments)),
    ),
    Action(
        name="redeploy_building",
        description=tool_description("redeploy_building"),
        input_schema=tool_input_schema("redeploy_building", {
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.redeploy_building(**dict(arguments)),
    ),
    Action(
        name="set_building_repair",
        description=tool_description("set_building_repair"),
        input_schema=tool_input_schema("set_building_repair", {
            "type": "object",
            "required": ["building_ids", "on"],
            "properties": {
                "building_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                                 "items": {"type": "integer", "minimum": 0}},
                "on": {"type": "boolean"},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.set_building_repair(**dict(arguments)),
    ),
    Action(
        name="set_primary_factory",
        description=tool_description("set_primary_factory"),
        input_schema=tool_input_schema("set_primary_factory", {
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.set_primary_factory(**dict(arguments)),
    ),
    Action(
        name="set_rally_point",
        description=tool_description("set_rally_point"),
        input_schema=tool_input_schema("set_rally_point", {
            "type": "object",
            "required": ["building_id", "x", "y"],
            "properties": {
                "building_id": {"type": "integer", "minimum": 0},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.set_rally_point(**dict(arguments)),
    ),
    Action(
        name="unload_building",
        description=tool_description("unload_building"),
        input_schema=tool_input_schema("unload_building", {
            "type": "object",
            "required": ["building_id"],
            "properties": {"building_id": {"type": "integer", "minimum": 0}},
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.unload_building(**dict(arguments)),
    ),
    Action(
        name="launch_superweapon",
        description=tool_description("launch_superweapon"),
        input_schema=tool_input_schema("launch_superweapon", {
            "type": "object",
            "required": ["superweapon", "x", "y"],
            "properties": {
                "superweapon": {"type": "integer", "minimum": 0, "maximum": 11},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.launch_superweapon(**dict(arguments)),
    ),
    Action(
        name="launch_chronosphere",
        description=tool_description("launch_chronosphere"),
        input_schema=tool_input_schema("launch_chronosphere", {
            "type": "object",
            "required": ["source_x", "source_y", "target_x", "target_y"],
            "properties": {
                name: {"type": "integer", "minimum": 0, "maximum": 32767}
                for name in ("source_x", "source_y", "target_x", "target_y")
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.launch_chronosphere(**dict(arguments)),
    ),
    Action(
        name="set_group",
        description=tool_description("set_group"),
        input_schema=tool_input_schema("set_group", {
            "type": "object",
            "required": ["name", "unit_ids"],
            "properties": {
                "name": {"type": "string", "minLength": 1, "maxLength": 32},
                "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                             "items": {"type": "integer", "minimum": 0}},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.set_group(**dict(arguments)),
    ),
    Action(
        name="query_groups",
        description=tool_description("query_groups"),
        input_schema=tool_input_schema("query_groups", {"type": "object", "properties": {},
                      "additionalProperties": False}),
        invoke=lambda port, arguments: port.query_groups(**dict(arguments)),
    ),
    Action(
        name="clear_group",
        description=tool_description("clear_group"),
        input_schema=tool_input_schema("clear_group", {
            "type": "object",
            "required": ["name"],
            "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 32}},
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.clear_group(**dict(arguments)),
    ),
)
