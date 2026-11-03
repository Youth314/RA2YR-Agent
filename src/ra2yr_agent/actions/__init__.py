"""Action catalog: every tool and event handler this server can expose."""

from __future__ import annotations

from . import build, events, observe, orders
from .base import Action
from .validation import with_schema_validation

ACTIONS: tuple[Action, ...] = tuple(
    with_schema_validation(action)
    for action in observe.ACTIONS + build.ACTIONS + orders.ACTIONS + events.ACTIONS
)

ACTION_NAMES: frozenset[str] = frozenset(action.name for action in ACTIONS)
#: Names that actually appear in `tools/list`; event-only Actions never do.
TOOL_NAMES: frozenset[str] = frozenset(action.name for action in ACTIONS
                                      if action.exposes_tool)


def by_name() -> dict[str, Action]:
    """Index the frozen catalog for request dispatch."""
    return {action.name: action for action in ACTIONS}
