"""Minimal read-only Action example."""

from __future__ import annotations

from typing import Any

from ra2yr_agent.engine_port import EnginePort


def observe_visible_units(
    engine: EnginePort,
    *,
    owner_id: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Return a bounded list of units visible in explored map cells."""
    return engine.query_units(owner_id=owner_id, limit=limit)
