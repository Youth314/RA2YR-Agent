#!/usr/bin/env python3
"""Exercise raw adapter diagnostics and split observations without commands."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.engine_port import EnginePort  # noqa: E402
from ra2yr_agent.engine.ra2yrcpp.observations import (  # noqa: E402
    READ_VALUE_FIELDS,
    RA2YRCppObservationReader,
)


def main() -> int:
    engine = EnginePort()
    refreshed = engine.refresh_state()
    info = engine.get_game_info()
    own = engine.get_player_state()
    units = engine.query_units(fields=[])
    buildings = engine.query_buildings(fields=[])
    # Raw endpoint smoke checks belong to the adapter, not the public game API.
    reader = RA2YRCppObservationReader()
    system = reader.get_system_state()
    reads = {}
    for field in READ_VALUE_FIELDS:
        value = reader.read_value(field)
        reads[field] = value.data.HasField(field)
    print({
        "system_state_received": bool(system.state.ListFields()),
        "stage": refreshed["stage"].name,
        "frame": refreshed["frame"],
        "players_received": len(info["players"]),
        "own_player_received": own["player"] is not None,
        "visible_unit_count": units["returned"],
        "visible_building_count": buildings["returned"],
        "read_value_fields_received": reads,
    })
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"observation smoke failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
