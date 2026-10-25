"""Unit-order Actions: they dispatch to the game loop and never await outcomes."""

from __future__ import annotations

from typing import Any

from .base import Action


def unit_order_schema(actions: list[str], target_fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["unit_ids", "action", *target_fields],
        "properties": {
            "unit_ids": {"type": "array", "minItems": 1, "uniqueItems": True,
                         "items": {"type": "integer", "minimum": 0}},
            "action": {"enum": actions},
            **target_fields,
        },
        "additionalProperties": False,
    }


def unit_order_description(actions: list[str], target_fields: dict[str, Any]) -> str:
    target = (
        "x/y are map cell indices, not engine coordinates. " if "x" in target_fields else
        "target_id identifies a currently observed unit or building. " if "target_id" in target_fields
        else "No target or destination is required. deploy uses the unit's native deployment action. "
    )
    return (
        f"Issue {', '.join(actions)} orders to currently observed, locally owned units "
        "using IDs from query_units. "
        f"{target}submitted=true acknowledges game-loop dispatch, NOT arrival, damage or "
        "task success. This is fire-and-forget: inspect subsequent observations yourself. "
        "Unknown or partial submission must not be automatically retried."
        + (" capture and repair both use the engineer enter/capture mission; the game "
           "decides whether the target is repaired or captured."
           if "capture" in actions else "")
    )


ACTIONS = (
    Action(
        name="order_units_to_cell",
        description=unit_order_description(["move", "attack_move"], {"x": {}, "y": {}}),
        input_schema=unit_order_schema(["move", "attack_move"], {
            "x": {"type": "integer", "minimum": 0},
            "y": {"type": "integer", "minimum": 0},
        }),
        invoke=lambda port, arguments: port.order_units_to_cell(**dict(arguments)),
    ),
    Action(
        name="order_units_to_target",
        description=unit_order_description(["attack", "capture", "repair"],
                                           {"target_id": {}}),
        input_schema=unit_order_schema(["attack", "capture", "repair"], {
            "target_id": {"type": "integer", "minimum": 0},
        }),
        invoke=lambda port, arguments: port.order_units_to_target(**dict(arguments)),
    ),
    Action(
        name="order_units",
        description=unit_order_description(["stop", "deploy"], {}),
        input_schema=unit_order_schema(["stop", "deploy"], {}),
        invoke=lambda port, arguments: port.order_units(**dict(arguments)),
    ),
)
