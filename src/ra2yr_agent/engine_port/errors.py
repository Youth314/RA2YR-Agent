"""Stable boundary errors raised by EnginePort write paths.

Codes describe what the caller can do next; they are mapped to MCP ``ToolError``
at the transport edge so Actions stay independent of the MCP package.
"""

from __future__ import annotations

CODES = frozenset({
    "invalid_arguments",
    "not_in_game",
    "game_not_running",
    "not_multiplayer",
    "beacon_limit",
    "beacon_occupied",
    "unsupported_house",
    "type_unavailable",
    "target_unavailable",
    "no_usable_units",
    "cell_unavailable",
    "command_failed",
    "not_ready",
    "not_charged",
    "not_in_production",
})

NEXT_ACTION = {
    "invalid_arguments": "fix_arguments",
    "not_in_game": "wait_for_start",
    "game_not_running": "wait_for_start",
    "not_multiplayer": "stop",
    "beacon_limit": "remove_beacon",
    "beacon_occupied": "choose_cell",
    "unsupported_house": "stop",
    "type_unavailable": "query_buildable",
    "target_unavailable": "query_target",
    "no_usable_units": "query_units",
    "cell_unavailable": "place_query",
    "command_failed": "stop",
    "not_ready": "wait",
    "not_charged": "wait",
    "not_in_production": "query_production",
}


class ActionError(ValueError):
    """A write-path rejection with a stable code and retryability."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        if code not in CODES:
            raise ValueError(f"unknown action error code: {code}")
        super().__init__(message)
        self.code = code
        self.retryable = retryable

    @property
    def action(self) -> str:
        return NEXT_ACTION[self.code]
