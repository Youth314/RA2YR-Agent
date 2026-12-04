"""Compatibility shim: Action loading now lives in :mod:`ra2yr_agent.actions.loader`.

The old learning loader read ``<home>/learning/actions.json`` and treated
extensions as a separate registry. Both packaged defaults and user extensions
now share one file scanner, so this module only re-exports the new API.
"""

from __future__ import annotations

from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.loader import (LoadedActions, action_id, load_actions,
                                        seed_defaults, sync_defaults,
                                        validate_action)

LearningActions = LoadedActions


def load_learning_actions(home=None, *, reserved=None) -> LoadedActions:
    """Deprecated name for :func:`load_actions`; ``reserved`` is ignored."""
    return load_actions(home)


def validate_learning_actions(home=None, *, reserved=None) -> LoadedActions:
    """Offline validation entry point; same snapshot as :func:`load_actions`."""
    return load_actions(home)


__all__ = ["Action", "LearningActions", "action_id", "load_learning_actions",
           "load_actions", "seed_defaults", "sync_defaults",
           "validate_action", "validate_learning_actions"]
