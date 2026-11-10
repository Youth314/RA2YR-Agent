"""Action catalog: every tool and event handler this server can expose.

Built-in and user Actions share one file loader; this module only exposes the
packaged snapshot for code that does not provide an application home.
"""

from __future__ import annotations

from .base import Action
from .loader import LoadedActions, action_id, load_actions, validate_action

_BUNDLED: LoadedActions = load_actions()

ACTIONS: tuple[Action, ...] = _BUNDLED.actions
#: Stable ids; configuration switches are keyed by id.
ACTION_NAMES: frozenset[str] = frozenset(action_id(action) for action in ACTIONS)
#: Names that actually appear in ``tools/list``; event-only Actions never do.
TOOL_NAMES: frozenset[str] = frozenset(action.name for action in ACTIONS
                                      if action.exposes_tool)


def by_name() -> dict[str, Action]:
    """Index the packaged catalog by model-facing tool/action name."""
    return {action.name: action for action in ACTIONS}


__all__ = ["ACTIONS", "ACTION_NAMES", "TOOL_NAMES", "Action", "LoadedActions",
           "action_id", "by_name", "load_actions", "validate_action"]
