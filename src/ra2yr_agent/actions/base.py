"""Declarative Actions: the only source of model-facing game tools.

An Action owns its name, description, JSON schema, argument validation and
implementation together, so a tool cannot drift away from what it executes.
`EnginePort` stays a game API that Actions call; it knows nothing about tools.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Action:
    """One callable unit of gameplay the model may invoke."""

    name: str
    description: str
    input_schema: dict[str, Any]
    #: Runs against the EnginePort instance that the host provides.
    invoke: Callable[[Any, Mapping[str, Any]], Any]
    #: Rejects bad arguments before anything reaches the game.
    validate: Callable[[Mapping[str, Any]], None] | None = None

    def tool_definition(self) -> dict[str, Any]:
        """Describe this Action the way MCP `tools/list` expects."""
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema}


def empty_object_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)
