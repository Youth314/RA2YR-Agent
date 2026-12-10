"""Read-only RA2YRCpp state commands."""

from __future__ import annotations

from typing import Any, Callable

from .async_client import RA2YRCppAsyncClient
from .client import RA2YRCppClient


READ_VALUE_FIELDS = (
    "game_state",
    "map_data",
    "initial_game_state",
    "event_buffer",
    "map_data_soa",
    "load_state",
    "current_frame",
    "object_diff",
)


class RA2YRCppObservationReader:
    def __init__(self, client: RA2YRCppClient | None = None,
                 async_client: RA2YRCppAsyncClient | None = None,
                 async_provider: Callable[[], RA2YRCppAsyncClient] | None = None) -> None:
        self.client = client or RA2YRCppClient()
        self.proto = self.client._proto
        self._async_client = async_client
        self._async_provider = async_provider

    def get_system_state(self) -> Any:
        """Call the upstream GetSystemState command."""
        return self.client.execute(self.proto.commands_builtin.GetSystemState())

    def get_game_state_endpoint(self) -> Any:
        """Call GetGameState directly; this can unpause single-step mode."""
        return self.client.execute(self.proto.commands_yr.GetGameState())

    @property
    def async_client(self) -> RA2YRCppAsyncClient:
        """Open the persistent connection lazily; it is only needed by async commands."""
        if self._async_provider is not None:
            return self._async_provider()
        if self._async_client is None:
            self._async_client = RA2YRCppAsyncClient(
                host=self.client.host, port=self.client.port,
                timeout=max(self.client._timeout, 10.0))
        return self._async_client

    def list_buildable(self, *, include_unavailable: bool = False) -> Any:
        """Ask the engine which types the local house can build right now."""
        request = self.proto.list_buildable.ListBuildable(
            include_unavailable=include_unavailable
        )
        return self.async_client.execute(request)

    def read_value(self, field: str) -> Any:
        """Call ReadValue with exactly one supported StorageValue selector."""
        if field not in READ_VALUE_FIELDS:
            choices = ", ".join(READ_VALUE_FIELDS)
            raise ValueError(f"field must be one of: {choices}")
        request = self.proto.commands_yr.ReadValue()
        value = getattr(request.data, field)
        if hasattr(value, "SetInParent"):
            value.SetInParent()
        elif field == "current_frame":
            # Scalar proto fields have no SetInParent; a non-default value
            # marks the selector, and C++ overwrites it with the live frame.
            request.data.current_frame = 1
        else:
            raise ValueError(f"unsupported scalar read field: {field}")
        return self.client.execute(request)
