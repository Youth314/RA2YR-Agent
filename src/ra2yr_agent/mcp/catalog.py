"""Tool table assembled from Actions plus process lifecycle tools.

Nothing is derived from ``EnginePort`` itself: an Action is visible only when it
is declared here, and the deployment configuration may still switch it off.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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


@dataclass(frozen=True)
class ToolCatalog:
    """Everything the transport layer needs to answer list/call."""

    tools: tuple[dict[str, Any], ...]
    actions: dict[str, Action]
    lifecycle: frozenset[str]
    disabled: frozenset[str]
    source: str | None

    def action(self, name: str) -> Action | None:
        return self.actions.get(name)


def build_catalog(settings: ToolSettings | None = None) -> ToolCatalog:
    settings = settings or load_settings()
    actions = by_name()
    tools: list[dict[str, Any]] = [
        action.tool_definition() for name, action in actions.items()
        if name in settings.enabled
    ]
    tools.extend(tool for tool in LIFECYCLE_TOOLS if tool["name"] in settings.enabled)
    enabled_actions = {name: action for name, action in actions.items()
                       if name in settings.enabled}
    return ToolCatalog(
        tools=tuple(tools),
        actions=enabled_actions,
        lifecycle=frozenset(name for name in LIFECYCLE_NAMES if name in settings.enabled),
        disabled=settings.disabled,
        source=settings.source,
    )
