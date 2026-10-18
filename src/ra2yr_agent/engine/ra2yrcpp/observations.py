"""Read-only RA2YRCpp state commands."""

from __future__ import annotations

from typing import Any

from .client import RA2YRCppClient


READ_VALUE_FIELDS = (
    "game_state",
    "map_data",
    "initial_game_state",
    "event_buffer",
    "map_data_soa",
    "load_state",
)


class RA2YRCppObservationReader:
    def __init__(self, client: RA2YRCppClient | None = None) -> None:
        self.client = client or RA2YRCppClient()
        self.proto = self.client._proto

    def get_system_state(self) -> Any:
        """Call the upstream GetSystemState command."""
        return self.client.execute(self.proto.commands_builtin.GetSystemState())

    def get_game_state_endpoint(self) -> Any:
        """Call GetGameState directly; this can unpause single-step mode."""
        return self.client.execute(self.proto.commands_yr.GetGameState())

    def read_value(self, field: str) -> Any:
        """Call ReadValue with exactly one supported StorageValue selector."""
        if field not in READ_VALUE_FIELDS:
            choices = ", ".join(READ_VALUE_FIELDS)
            raise ValueError(f"field must be one of: {choices}")
        request = self.proto.commands_yr.ReadValue()
        getattr(request.data, field).SetInParent()
        return self.client.execute(request)
