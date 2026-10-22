"""Stable read-only observation API for trusted Action code."""

from __future__ import annotations

import os
from collections.abc import Sequence
from typing import Any

from ..engine.object_pool import ObjectPool, validate_unit_query
from ..engine.observations import UNIT_TYPES
from ..engine.proto_view import ReadOnlyProtoView
from ..engine.state import GameStage, project_current_state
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
        self._pool = ObjectPool()
        self._pool_ready = False
        self._pool_signature: tuple | None = None

    def get_system_state(self) -> ReadOnlyProtoView:
        """Return the GetSystemState response, with runtime pointers hidden."""
        response = self._reader.get_system_state()
        return ReadOnlyProtoView(response.state)

    def get_game_state(self) -> ReadOnlyProtoView:
        """Return the current snapshot through side-effect-free ReadValue."""
        response = self._reader.read_value("game_state")
        return ReadOnlyProtoView(response.data.game_state)

    def get_current_state(self, *, limit: int = 200) -> dict[str, Any]:
        """Return readable player, unit and building state, without raw addresses.

        Game state and map data are separate reads, not an atomic snapshot.
        Each visible-object list has its own limit and explicit truncation flag.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("limit must be an integer from 1 to 1000")
        self._pool_ready = False
        state = self._reader.read_value("game_state").data.game_state
        map_data = None
        type_catalog = ()
        if state.stage == GameStage.IN_GAME:
            map_data = self._reader.read_value("map_data").data.map_data
            if not state.object_types:
                # Upstream includes the type catalog only in the first snapshot.
                initial = self._reader.read_value("initial_game_state").data.initial_game_state
                current_houses = {(house.self, house.array_index) for house in state.houses if house.self}
                initial_houses = {(house.self, house.array_index) for house in initial.houses if house.self}
                if initial.current_frame <= state.current_frame and current_houses == initial_houses:
                    type_catalog = initial.object_types
        observed = []
        result = project_current_state(
            state, map_data, limit=limit, type_catalog=type_catalog, object_sink=observed,
        )
        if result["stage"] != GameStage.IN_GAME:
            self._pool.reset()
            self._pool.frame = state.current_frame
            self._pool_signature = None
        else:
            signature = (
                result["player"]["house_id"],
                tuple(sorted((house.self, house.array_index) for house in state.houses if house.self)),
            )
            if (signature != self._pool_signature or
                    (self._pool.frame is not None and state.current_frame < self._pool.frame)):
                self._pool.reset()
            live_addresses = {obj.pointer_self for obj in state.objects
                              if obj.pointer_self and (obj.object_type in UNIT_TYPES or obj.object_type == 6)}
            self._pool.update(live_addresses, observed, frame=state.current_frame,
                              player_id=result["player"]["house_id"])
            self._pool_signature = signature
            for key in ("units", "buildings"):
                result[key] = self._pool.rows(key)[:limit]
        self._pool_ready = True
        return result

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
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Query the observation pool; refresh only if not initialized/ready.

        Call get_current_state() to explicitly refresh before multiple local
        queries. Invisible records contain last-seen data, not hidden updates.
        """
        validate_unit_query(id, type_name, owner, visible, fields)
        if not self._pool_ready:
            self.get_current_state()
        return self._pool.query_units(id=id, type_name=type_name, owner=owner,
                                      visible=visible, fields=fields)
