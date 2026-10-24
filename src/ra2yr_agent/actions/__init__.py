"""Action catalog: the single list of gameplay tools this server can expose."""

from __future__ import annotations

from . import build, observe, orders
from .base import Action

ACTIONS: tuple[Action, ...] = observe.ACTIONS + build.ACTIONS + orders.ACTIONS

ACTION_NAMES: frozenset[str] = frozenset(action.name for action in ACTIONS)


def by_name() -> dict[str, Action]:
    """Index the frozen catalog for request dispatch."""
    return {action.name: action for action in ACTIONS}
