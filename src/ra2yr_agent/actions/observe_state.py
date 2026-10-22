"""Minimal read-only Action example."""

from __future__ import annotations

from typing import Any

from ra2yr_agent.engine_port import EnginePort


def observe_visible_units(
    engine: EnginePort,
    *,
    owner: int | str | None = None,
) -> dict[str, Any]:
    """Refresh once, then query the observation pool with readable fields."""
    engine.get_current_state(limit=1)
    return engine.query_units(owner=owner, visible=True)
