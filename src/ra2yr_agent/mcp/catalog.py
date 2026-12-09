"""Tool table assembled from Actions plus process lifecycle tools.

Nothing is derived from ``EnginePort`` itself: an Action is visible only when it
is declared here, and the deployment configuration may still switch it off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.loader import action_id, load_actions
from ra2yr_agent.prompts import tool_description, tool_input_schema

from ra2yr_agent.paths import AgentHome

from .config import ToolSettings, load_settings


LIFECYCLE_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "register_match",
        "description": tool_description("register_match"),
        "inputSchema": tool_input_schema("register_match", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "get_seat_keys",
        "description": tool_description("get_seat_keys"),
        "inputSchema": tool_input_schema("get_seat_keys", {
            "type": "object",
            "properties": {"match": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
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
        "name": "reload_actions",
        "description": tool_description("reload_actions"),
        "inputSchema": tool_input_schema("reload_actions", {
            "type": "object", "properties": {}, "additionalProperties": False,
        }),
    },
    {
        "name": "sync_actions",
        "description": tool_description("sync_actions"),
        "inputSchema": tool_input_schema("sync_actions", {
            "type": "object", "properties": {}, "additionalProperties": False,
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
)

SYSTEM_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "game_python",
        "description": tool_description("game_python"),
        "inputSchema": tool_input_schema("game_python", {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "file": {"type": "string"},
                "timeout_s": {"type": "number", "minimum": 1, "maximum": 120,
                              "default": 30},
                "reset": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        }),
    },
)

SYSTEM_NAMES = frozenset(tool["name"] for tool in SYSTEM_TOOLS)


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
    system: frozenset[str]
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
    loaded = load_actions(AgentHome.from_env(required=False))
    by_id = {action_id(action): action for action in loaded.actions}
    settings = settings or load_settings(known=frozenset(by_id))
    # ``actions.json`` is the action switch; deployment config can narrow it
    # further but never re-enable something the action tree disabled.
    enabled = loaded.enabled & settings.enabled
    gameplay_tools: list[dict[str, Any]] = []
    for identity, action in by_id.items():
        if identity not in enabled or not action.exposes_tool:
            continue
        tool = action.tool_definition()
        if identity in loaded.extensions:
            tool = {**tool, "_meta": {"ra2yr_extension": True}}
        gameplay_tools.append(tool)
    tools: list[dict[str, Any]] = [*gameplay_tools, *LIFECYCLE_TOOLS, *SYSTEM_TOOLS]
    enabled_actions = {action.name: action for identity, action in by_id.items()
                       if identity in enabled}
    disabled_ids = (set(by_id) - loaded.enabled) | set(settings.disabled)
    disabled_names = frozenset(action.name for identity, action in by_id.items()
                               if identity in disabled_ids)
    return ToolCatalog(
        tools=tuple(tools),
        actions=enabled_actions,
        lifecycle=LIFECYCLE_NAMES,
        system=SYSTEM_NAMES,
        disabled=disabled_names,
        source=settings.source,
    )
