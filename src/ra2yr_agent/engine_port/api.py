"""Stable read-only observation API for trusted Action code."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from typing import Any

from ..engine.observations import query_visible_units
from ..engine.proto_view import ReadOnlyProtoView
from ..engine.ra2yrcpp.client import RA2YRCppClient
from ..engine.ra2yrcpp.observations import RA2YRCppObservationReader


class EnginePort:
    """Expose read-only RA2YRCpp state and safe unit queries to Actions."""

    def __init__(self, reader: RA2YRCppObservationReader | None = None) -> None:
        if reader is None:
            host = os.environ.get("RA2YR_HOST", "127.0.0.1")
            port = int(os.environ.get("RA2YR_PORT", "14521"))
            timeout = float(os.environ.get("RA2YR_TIMEOUT", "5"))
            reader = RA2YRCppObservationReader(
                client=RA2YRCppClient(host=host, port=port, timeout=timeout)
            )
        self._reader = reader

    def get_system_state(self) -> ReadOnlyProtoView:
        """Return the GetSystemState response, with runtime pointers hidden."""
        response = self._reader.get_system_state()
        return ReadOnlyProtoView(response.state)

    def get_game_state(self) -> ReadOnlyProtoView:
        """Return the current snapshot through side-effect-free ReadValue."""
        response = self._reader.read_value("game_state")
        return ReadOnlyProtoView(response.data.game_state)

    def get_game_state_endpoint(self) -> ReadOnlyProtoView:
        """Call upstream GetGameState directly.

        RA2YRCpp's handler can unpause the game when single-step mode is enabled;
        use get_game_state() for routine read-only observations.
        """
        response = self._reader.get_game_state_endpoint()
        return ReadOnlyProtoView(response.state)

    def read_value(self, field: str) -> ReadOnlyProtoView:
        """Read one upstream StorageValue branch without renaming fields."""
        return ReadOnlyProtoView(self._reader.read_value(field))

    def query_units(
        self,
        *,
        owner_id: int | None = None,
        filters: Sequence[Mapping[str, Any]] = (),
        fields: Sequence[str] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Query units in explored cells; clipping precedes all filters."""
        state = self._reader.read_value("game_state").data.game_state
        map_data = self._reader.read_value("map_data").data.map_data
        return query_visible_units(
            state,
            map_data,
            owner_id=owner_id,
            filters=filters,
            fields=fields,
            limit=limit,
        )
