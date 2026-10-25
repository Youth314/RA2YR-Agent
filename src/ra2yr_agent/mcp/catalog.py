"""Tool table assembled from Actions plus process lifecycle tools.

Nothing is derived from ``EnginePort`` itself: an Action is visible only when it
is declared here, and the deployment configuration may still switch it off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ra2yr_agent.actions import Action, by_name

from .config import ToolSettings, load_settings


LIFECYCLE_TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "start_game",
        "description": (
            "Start the prepared game instance, or report the one already running. "
            "Starting the game does not start a match and has no effect on the current session."),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_game_status",
        "description": (
            "Report the game process id, state and whether the observation service is ready. "
            "engine_ready means the port is listening, not that a match is in progress."),
        "inputSchema": {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        },
    },
    {
        "name": "connect_game",
        "description": (
            "Attach the command channel to the game instance that is running now. "
            "Safe to call repeatedly. Call it after a game restart or after an error that "
            "says the connection is stale; the reply reports the instance id, whether the "
            "game changed, and the connection state."),
        "inputSchema": {
            "type": "object",
            "properties": {"game_id": {"type": ["string", "null"], "minLength": 1}},
            "additionalProperties": False,
        },
    },
    {
        "name": "stop_game",
        "description": (
            "Close the game process. By default the window is asked to close and the call "
            "reports whether it exited; force=true terminates the process instead."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string", "minLength": 1},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["game_id"],
            "additionalProperties": False,
        },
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
    tools: list[dict[str, Any]] = [
        action.tool_definition() for name, action in actions.items()
        if name in settings.enabled and action.exposes_tool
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
