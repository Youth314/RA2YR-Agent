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
        "name": "release_host",
        "description": tool_description("release_host"),
        "inputSchema": tool_input_schema("release_host", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "get_current_match",
        "description": tool_description("get_current_match"),
        "inputSchema": tool_input_schema("get_current_match", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "list_matches",
        "description": tool_description("list_matches"),
        "inputSchema": tool_input_schema("list_matches", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "start_match",
        "description": tool_description("start_match"),
        "inputSchema": tool_input_schema("start_match", {
            "type": "object",
            "properties": {"match": {"type": "string", "minLength": 1}},
            "required": ["match"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "stop_match",
        "description": tool_description("stop_match"),
        "inputSchema": tool_input_schema("stop_match", {
            "type": "object",
            "properties": {
                "match": {"type": "string", "minLength": 1},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["match"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "rotate_seat",
        "description": tool_description("rotate_seat"),
        "inputSchema": tool_input_schema("rotate_seat", {
            "type": "object",
            "properties": {
                "match": {"type": "string", "minLength": 1},
                "seat": {"type": "integer", "minimum": 0},
            },
            "required": ["match", "seat"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "report_to_host",
        "description": tool_description("report_to_host"),
        "inputSchema": tool_input_schema("report_to_host", {
            "type": "object",
            "properties": {"text": {"type": "string", "minLength": 1}},
            "required": ["text"],
            "additionalProperties": False,
        }),
    },
    {
        "name": "message_player",
        "description": tool_description("message_player"),
        "inputSchema": tool_input_schema("message_player", {
            "type": "object",
            "properties": {
                "match": {"type": "string", "minLength": 1},
                "seat": {"type": "integer", "minimum": 0},
                "text": {"type": "string", "minLength": 1},
            },
            "required": ["match", "seat", "text"],
            "additionalProperties": False,
        }),
    },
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
        "name": "connect_seat",
        "description": tool_description("connect_seat"),
        "inputSchema": tool_input_schema("connect_seat", {
            "type": "object",
            "properties": {"key": {"type": "string", "minLength": 1}},
            "required": ["key"],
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
    _installed: dict[int, list[Callable[[], None]]] = field(default_factory=dict,
                                                            compare=False, repr=False)

    def action(self, name: str) -> Action | None:
        return self.actions.get(name)

    def install(self, port: Any) -> None:
        """Wire every enabled event Action to this port exactly once.

        A server may hold several ports (one per seat), so installation is keyed
        by port instead of being a one-shot flag.
        """
        key = id(port)
        if key in self._installed:
            return
        unsubscribers = []
        for action in self.actions.values():
            if action.handles_events:
                unsubscribers.append(port.subscribe_events(handler_for(action, port)))
        self._installed[key] = unsubscribers

    def close(self) -> None:
        """Stop delivering events to this catalog's handlers."""
        for unsubscribers in self._installed.values():
            while unsubscribers:
                unsubscribers.pop()()
        self._installed.clear()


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
