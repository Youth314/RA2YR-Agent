"""Per-deployment Action switches read from a JSON file.

The file can only narrow what the server exposes: a name that no Action or
lifecycle tool provides is an error, so a typo cannot silently leave a
dangerous tool enabled.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ra2yr_agent.paths import config_path

CONFIG_ENV = "RA2YR_ACTIONS_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / "config/actions.local.json"


@dataclass(frozen=True)
class ToolSettings:
    """Which tool names are enabled, and where that decision came from."""

    enabled: frozenset[str]
    disabled: frozenset[str]
    source: str | None


def load_settings(path: Path | None = None, *,
                  known: frozenset[str] | set[str] | None = None) -> ToolSettings:
    """Read the switches; a missing file enables every known tool."""
    target = path or (Path(os.environ[CONFIG_ENV]) if CONFIG_ENV in os.environ
                      else (config_path("actions.local.json")
                            if os.environ.get("RA2YR_AGENT_HOME") else DEFAULT_CONFIG))
    known = _known_names() if known is None else frozenset(known)
    if not target.is_file():
        return ToolSettings(enabled=frozenset(known), disabled=frozenset(), source=None)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read Action configuration {target}: {exc}") from exc
    default, switches = _parse(data, target)
    unknown = sorted(set(switches) - known)
    if unknown:
        raise ValueError(
            f"unknown tool name(s) in {target}: {', '.join(unknown)}; "
            f"known tools are: {', '.join(sorted(known))}")
    enabled = {name for name in known if switches.get(name, default)}
    disabled = {name for name in known if not switches.get(name, default)}
    return ToolSettings(enabled=frozenset(enabled), disabled=frozenset(disabled),
                        source=str(target))


def _parse(data: Any, target: Path) -> tuple[bool, dict[str, bool]]:
    if not isinstance(data, dict):
        raise ValueError(f"{target} must contain a JSON object")
    extra = set(data) - {"default", "tools"}
    if extra:
        raise ValueError(f"{target} has unsupported keys: {', '.join(sorted(extra))}")
    default = data.get("default", True)
    if not isinstance(default, bool):
        raise ValueError(f'"default" in {target} must be true or false')
    switches = data.get("tools", {})
    if not isinstance(switches, dict):
        raise ValueError(f'"tools" in {target} must be an object')
    for name, value in switches.items():
        if not isinstance(value, bool):
            raise ValueError(f'tool "{name}" in {target} must be true or false')
    return default, switches


def _known_names() -> frozenset[str]:
    """Only Actions are configurable, keyed by stable id."""
    from ra2yr_agent.actions.loader import action_id, load_actions
    from ra2yr_agent.paths import AgentHome

    loaded = load_actions(AgentHome.from_env(required=False))
    # Deployment config may name built-ins before the learning tree is seeded.
    from ra2yr_agent.actions import ACTION_NAMES

    return frozenset(action_id(action) for action in loaded.actions) | ACTION_NAMES
