#!/usr/bin/env python3
"""Read each Phase 1 observation endpoint without printing raw state."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ra2yr_agent.engine_port import EnginePort  # noqa: E402
from ra2yr_agent.engine.ra2yrcpp.observations import READ_VALUE_FIELDS  # noqa: E402


def main() -> int:
    engine = EnginePort()
    system = engine.get_system_state().to_dict()
    state = engine.get_game_state()
    reads = {}
    for field in READ_VALUE_FIELDS:
        value = engine.read_value(field)
        reads[field] = value.data.has_field(field)
    readable = engine.get_current_state(limit=1)
    result = engine.query_units(fields=[])
    summary = {
        "system_state_received": bool(system),
        "stage": state.stage,
        "frame": state.current_frame,
        "read_value_fields_received": reads,
        "visible_unit_sample_count": result["returned"],
        "readable_stage": readable["stage"].name,
        "readable_unit_sample_count": len(readable["units"]),
        "readable_building_sample_count": len(readable["buildings"]),
        "readable_lists_truncated": readable["truncated"],
    }
    print(summary)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"observation smoke failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
