"""Build Actions: what can be produced, and the commands that change production."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ra2yr_agent.prompts import tool_description, tool_input_schema

from ra2yr_agent.actions.base import Action, require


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
        require(not isinstance(raw, bool) and isinstance(raw, int) and raw >= 0,
                f"{key} must be a nonnegative integer cell index")


def _validate_place_query(arguments: Mapping[str, Any]) -> None:
    value = arguments.get("type")
    require(isinstance(value, str) and bool(value.strip()),
            "type must be a nonempty string")
    cells = arguments.get("cells")
    require(isinstance(cells, list) and bool(cells),
            "cells must be a nonempty list of [x, y] pairs")
    for pair in cells:
        require(isinstance(pair, list) and len(pair) == 2,
                "each cell must be an [x, y] pair")
        for coordinate in pair:
            require(not isinstance(coordinate, bool) and isinstance(coordinate, int)
                    and coordinate >= 0,
                    "cell coordinates must be nonnegative integers")


def _validate_control(arguments: Mapping[str, Any]) -> None:
    count = arguments.get("count", 1)
    require(not isinstance(count, bool) and isinstance(count, int) and 1 <= count <= 64,
            "count must be an integer from 1 to 64")


ACTIONS = (
    Action(
        name="list_buildable",
        description=tool_description("list_buildable"),
        input_schema=tool_input_schema("list_buildable", {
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
        }),
        invoke=lambda port, arguments: port.list_buildable(**dict(arguments)),
    ),
    Action(
        name="produce",
        description=tool_description("produce"),
        input_schema=tool_input_schema("produce", {
            "type": "object",
            "required": ["type"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "count": {"type": "integer", "minimum": 1, "maximum": 64, "default": 1},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.produce(**dict(arguments)),
        validate=_validate_produce,
    ),
    Action(
        name="place_query",
        description=tool_description("place_query"),
        input_schema=tool_input_schema("place_query", {
            "type": "object",
            "required": ["type", "cells"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "cells": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 1024,
                    "items": {
                        "type": "array",
                        "minItems": 2,
                        "maxItems": 2,
                        "items": {"type": "integer", "minimum": 0},
                    },
                },
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.place_query(**dict(arguments)),
        validate=_validate_place_query,
    ),
    Action(
        name="place_building",
        description=tool_description("place_building"),
        input_schema=tool_input_schema("place_building", {
            "type": "object",
            "required": ["type", "x", "y"],
            "properties": {
                "type": {"type": "string", "minLength": 1},
                "x": {"type": "integer", "minimum": 0},
                "y": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        }),
        invoke=lambda port, arguments: port.place_building(**dict(arguments)),
        validate=_validate_place,
    ),
    Action(
        name="control_production",
        description=tool_description("control_production"),
        input_schema=tool_input_schema("control_production", {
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
        }),
        invoke=lambda port, arguments: port.control_production(**dict(arguments)),
        validate=_validate_control,
    ),
)
