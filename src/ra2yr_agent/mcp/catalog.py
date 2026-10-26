"""Tool table assembled from Actions plus process lifecycle tools.

Nothing is derived from ``EnginePort`` itself: an Action is visible only when it
is declared here, and the deployment configuration may still switch it off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ra2yr_agent.actions import Action, by_name
from ra2yr_agent.prompts import (tool_description, tool_input_schema,
                                validate_tool_prompts)

from .config import ToolSettings, load_settings


LIFECYCLE_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "start_game",
        "description": tool_description("start_game"),
        "inputSchema": tool_input_schema("start_game", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "get_game_status",
        "description": tool_description("get_game_status"),
        "inputSchema": tool_input_schema("get_game_status", {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        }),
    },
    {
        "name": "connect_game",
        "description": tool_description("connect_game"),
        "inputSchema": tool_input_schema("connect_game", {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        }),
    },
    {
        "name": "stop_game",
        "description": tool_description("stop_game"),
        "inputSchema": tool_input_schema("stop_game", {
            "type": "object",
            "properties": {
                "game_id": {"type": "string", "minLength": 1},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["game_id"],
            "additionalProperties": False,
        }),
    },
)

LIFECYCLE_NAMES = frozenset(tool["name"] for tool in LIFECYCLE_TOOLS)


def handler_for(action: Action, port: Any) -> Callable[[dict[str, Any]], None]:
    """Adapt one Action to the port's event callback shape."""

    def handle(event: dict[str, Any]) -> None:
        if event.get("event") not in action.events:
            return
        action.on_event(port, event)

    return handle


@dataclass(frozen=True)
class ToolCatalog:
    """Everything the transport layer needs to answer list/call."""

    tools: tuple[dict[str, Any], ...]
    actions: dict[str, Action]
    lifecycle: frozenset[str]
    disabled: frozenset[str]
    source: str | None
    _unsubscribers: list[Callable[[], None]] = field(default_factory=list,
                                                     compare=False, repr=False)

    def action(self, name: str) -> Action | None:
        return self.actions.get(name)

    def install(self, port: Any) -> None:
        """Wire every enabled event Action to the port exactly once."""
        if self._unsubscribers:
            return
        for action in self.actions.values():
            if action.handles_events:
                self._unsubscribers.append(
                    port.subscribe_events(handler_for(action, port)))

    def close(self) -> None:
        """Stop delivering events to this catalog's handlers."""
        while self._unsubscribers:
            self._unsubscribers.pop()()


def build_catalog(settings: ToolSettings | None = None) -> ToolCatalog:
    settings = settings or load_settings()
    actions = by_name()
    gameplay_tools = [action.tool_definition() for action in actions.values()
                      if action.exposes_tool]
    validate_tool_prompts([*gameplay_tools, *LIFECYCLE_TOOLS])
    tools: list[dict[str, Any]] = [
        tool for tool in gameplay_tools if tool["name"] in settings.enabled
    ]
    # Lifecycle tools are infrastructure, not Actions: they are always present
    # and the Action switches cannot narrow them.
    tools.extend(LIFECYCLE_TOOLS)
    enabled_actions = {name: action for name, action in actions.items()
                       if name in settings.enabled}
    return ToolCatalog(
        tools=tuple(tools),
        actions=enabled_actions,
        lifecycle=LIFECYCLE_NAMES,
        disabled=settings.disabled,
        source=settings.source,
    )
