"""Minimal read-only Action example."""

from __future__ import annotations

from typing import Any

from ra2yr_agent.engine_port import EnginePort


def observe_visible_units(
    engine: EnginePort,
    *,
    owner: int | str | None = None,
) -> dict[str, Any]:
    """Check the current frame and query visible readable unit dictionaries."""
    return engine.query_units(owner=owner, visible=True)
