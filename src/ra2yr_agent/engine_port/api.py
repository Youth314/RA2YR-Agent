"""Readable read-only game API with shared, frame-keyed observation refresh."""

from __future__ import annotations

import os
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from ..engine.object_pool import ObjectPool, validate_query
from ..engine.buildable import KINDS, LINES, project_buildable
from ..engine.observations import UNIT_TYPES
from ..engine.state import GameStage, project_state
from ..engine.ra2yrcpp.client import RA2YRCppClient
from ..engine.ra2yrcpp.observations import RA2YRCppObservationReader


class EnginePort:
    """Expose readable observations; raw protocol access stays in the adapter."""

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
        self._cache_key: tuple | None = None
        self._game_info: dict[str, Any] = {}
        self._player_state: dict[str, Any] = {}

    def refresh_state(self, *, force: bool = False) -> dict[str, Any]:
        """Probe game state, fully refresh once per observed frame/roster key.

        The protocol has no frame-only read. Even a cache hit transfers game
        state, but skips map/catalog reads, projection and pool updates. A
        failed probe or full refresh invalidates readiness for the next call.
        """
        if not isinstance(force, bool):
            raise ValueError("force must be a boolean")
        was_ready = self._pool_ready
        self._pool_ready = False
        state = self._reader.read_value("game_state").data.game_state
        signature = tuple(sorted((house.self, house.array_index, house.current_player)
                                 for house in state.houses if house.self))
        key = (int(state.stage), state.current_frame, signature)
        if was_ready and not force and key == self._cache_key:
            self._pool_ready = True
            return {"stage": self._game_info["stage"], "frame": self._pool.frame, "refreshed": False}

        # Remember a detected match boundary even if later reads/projection fail.
        if (state.stage in (GameStage.NONE, GameStage.LOADING, GameStage.EXIT_GAME) or
                (self._pool_signature is not None and signature != self._pool_signature) or
                (self._pool.frame is not None and state.current_frame < self._pool.frame)):
            self._pool.reset()
            self._pool_signature = None
            self._cache_key = None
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
        game_info, player_state, observed = project_state(state, map_data, type_catalog=type_catalog)
        if game_info["stage"] != GameStage.IN_GAME:
            self._pool.reset()
            self._pool.frame = state.current_frame
            self._pool_signature = None
        else:
            live_addresses = {obj.pointer_self for obj in state.objects
                              if obj.pointer_self and (obj.object_type in UNIT_TYPES or obj.object_type == 6)}
            self._pool.update(live_addresses, observed, frame=state.current_frame,
                              player_id=player_state["player"]["house_id"])
            self._pool_signature = signature
        self._game_info = game_info
        self._player_state = player_state
        self._cache_key = key
        self._pool_ready = True
        return {"stage": game_info["stage"], "frame": self._pool.frame, "refreshed": True}

    def get_game_info(self) -> dict[str, Any]:
        """Return phase/frame and public House roster, without private economy."""
        self.refresh_state()
        return deepcopy(self._game_info)

    def get_player_state(self) -> dict[str, Any]:
        """Return the current player's own economy and identity, or player=None."""
        self.refresh_state()
        return deepcopy(self._player_state)

    def list_buildable(
        self, *, include_unavailable: bool = False, kind: str | None = None,
        line: str | None = None,
    ) -> dict[str, Any]:
        """Return the types the engine lets the local player build now."""
        if not isinstance(include_unavailable, bool):
            raise ValueError("include_unavailable must be a boolean")
        if kind is not None and kind not in KINDS:
            raise ValueError("kind must be one of: " + ", ".join(KINDS))
        if line is not None and line not in LINES:
            raise ValueError("line must be one of: " + ", ".join(LINES))
        response = self._reader.list_buildable(include_unavailable=include_unavailable)
        return project_buildable(response, kind=kind, line=line)

    def query_units(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Refresh if needed, then query unit dictionaries in the shared pool."""
        validate_query(id, type_name, owner, visible, fields)
        self.refresh_state()
        return self._pool.query_units(id=id, type_name=type_name, owner=owner,
                                      visible=visible, fields=fields)

    def query_buildings(
        self, *, id: int | None = None, type_name: str | None = None,
        owner: int | str | None = None, visible: bool | None = True,
        fields: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Refresh if needed, then query building dictionaries including garrison."""
        validate_query(id, type_name, owner, visible, fields, kind="buildings")
        self.refresh_state()
        return self._pool.query_buildings(id=id, type_name=type_name, owner=owner,
                                          visible=visible, fields=fields)
