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
    """One unit of gameplay: a model-facing tool, an event handler, or both.

    A tool declares `input_schema` and `invoke`; an event handler declares the
    game events it cares about and `on_event`. The catalog owns the wiring, so a
    handler never subscribes or unsubscribes by itself.
    """

    name: str
    description: str = ""
    #: Stable identity for switches and instance handles; defaults to ``name``.
    id: str = ""
    input_schema: dict[str, Any] | None = None
    #: Runs against the EnginePort instance that the host provides.
    invoke: Callable[[Any, Mapping[str, Any]], Any] | None = None
    #: Rejects bad arguments before anything reaches the game.
    validate: Callable[[Mapping[str, Any]], None] | None = None
    #: Game event names this Action reacts to; empty means it is not a handler.
    events: tuple[str, ...] = ()
    #: Called as on_event(port, event) when one of `events` arrives.
    on_event: Callable[[Any, Mapping[str, Any]], None] | None = None
    #: Async implementation: ``await run(ctx, trigger)`` for long or composed work.
    run: Callable[[Any, Any], Any] | None = None
    #: A tool call starts this Action and returns an instance instead of waiting.
    background: bool = False
    #: Background Actions are singletons unless this is true.
    multi_instance: bool = False
    #: Gameplay Actions require an in-game seat; management Actions do not.
    requires_game: bool = True
    #: Names of services this Action offers or needs.
    provides: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()

    @property
    def identity(self) -> str:
        return self.id or self.name

    @property
    def exposes_tool(self) -> bool:
        """Only Actions with a schema and an implementation become tools."""
        return self.input_schema is not None and (self.invoke is not None
                                                  or self.run is not None)

    @property
    def handles_events(self) -> bool:
        return bool(self.events) and (self.on_event is not None
                                      or self.run is not None)

    def tool_definition(self) -> dict[str, Any]:
        """Describe this Action the way MCP `tools/list` expects."""
        if not self.exposes_tool:
            raise ValueError(f"action {self.name!r} is not exposed as a tool")
        return {"name": self.name, "description": self.description,
                "inputSchema": self.input_schema}


def empty_object_schema() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "additionalProperties": False}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)
