"""Explicit, fail-closed loading of trusted HOME-local Python Actions.

Loading executes local Python, not sandboxed code. Paths and configuration are
checked before execution; no catalog is published until every Action is valid.
"""
from __future__ import annotations

import inspect
import json
import re
import sys
import types
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.validation import with_schema_validation
from ra2yr_agent.paths import AgentHome, _no_symlinks


@dataclass(frozen=True)
class LearningActions:
    actions: tuple[Action, ...] = ()
    enabled: frozenset[str] = frozenset()
    disabled: frozenset[str] = frozenset()
    source: str | None = None


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate learning configuration key: {key}")
        result[key] = value
    return result


def _module_path(root: Path, name: Any) -> Path:
    if (not isinstance(name, str) or not name or "\\" in name
            or "\x00" in name or Path(name).is_absolute()
            or any(part in {"", ".", ".."} for part in name.split("/"))):
        raise ValueError(f"learning module must be a relative path without '..': {name!r}")
    path = root / name
    if path.suffix != ".py":
        raise ValueError(f"learning module must have .py extension: {name}")
    _no_symlinks(path)
    if not path.is_file():
        raise ValueError(f"learning module is not a file: {path}")
    return path


def _chinese_text(value: Any, context: str) -> None:
    if (not isinstance(value, str) or not value.strip()
            or re.search(r"[\u3400-\u9fff]", value) is None):
        raise ValueError(f"{context} must be a nonblank Chinese description")


def validate_action(action: Action) -> Action:
    """Validate an extension's structure/text/schema and wrap its validator."""
    if not isinstance(action, Action):
        raise ValueError("learning module exports must contain only Action instances")
    if not isinstance(action.name, str) or re.fullmatch(r"[a-z][a-z0-9_]*", action.name) is None:
        raise ValueError("learning Action name must be snake_case")
    _chinese_text(action.description, f"Action {action.name}")
    for field in ("validate", "invoke", "on_event"):
        callback = getattr(action, field)
        candidates = (callback, getattr(callback, "__call__", None))
        if any(inspect.iscoroutinefunction(value) or inspect.isasyncgenfunction(value)
               or inspect.isgeneratorfunction(value) for value in candidates):
            raise ValueError(f"Action {action.name} {field} must be a synchronous callback")
    if action.validate is not None and not callable(action.validate):
        raise ValueError(f"Action {action.name} validate must be callable")
    if ((action.input_schema is None) != (action.invoke is None)
            or (action.invoke is not None and not callable(action.invoke))):
        raise ValueError(f"Action {action.name} must pair input_schema with callable invoke")
    if (not isinstance(action.events, tuple)
            or any(not isinstance(event, str) or not event.strip() for event in action.events)
            or bool(action.events) != (action.on_event is not None)
            or (action.on_event is not None and not callable(action.on_event))):
        raise ValueError(f"Action {action.name} must pair events with callable on_event")
    if not action.exposes_tool and not action.handles_events:
        raise ValueError(f"Action {action.name} is neither a tool nor an event handler")
    wrapped = with_schema_validation(action)
    if action.exposes_tool:
        if action.input_schema.get("type") != "object":
            raise ValueError(f"Action {action.name} input_schema must have type object")
        for name, schema in action.input_schema.get("properties", {}).items():
            _chinese_text(schema.get("description"), f"parameter {action.name}.{name}")
    return wrapped


def _load_module(path: Path) -> tuple[Action, ...]:
    name = f"_ra2yr_learning_{uuid.uuid4().hex}"
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    try:
        # Compile source directly: never create bytecode in the learning workspace,
        # and never reuse a timestamp-based import cache after an edit.
        exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
        has_action = hasattr(module, "ACTION")
        has_actions = hasattr(module, "ACTIONS")
        if not has_action and not has_actions:
            raise ValueError(f"{path} must export ACTION or ACTIONS")
        exported = module.ACTIONS if has_actions else (module.ACTION,)
        if not isinstance(exported, (tuple, list)) or not exported:
            raise ValueError(f"{path} ACTIONS must be a nonempty list or tuple")
        if has_action and has_actions and not any(module.ACTION is item for item in exported):
            raise ValueError(f"{path} ACTION must be included in ACTIONS")
        return tuple(validate_action(action) for action in exported)
    except Exception as exc:
        raise ValueError(f"cannot load learning module {path}: {exc}") from exc
    finally:
        sys.modules.pop(name, None)


def load_learning_actions(home: AgentHome | Path | None = None, *,
                          reserved: Iterable[str] | None = None) -> LearningActions:
    """Load one complete snapshot; missing HOME/config means no extensions.

    ``home`` is the application HOME, not its learning subdirectory. ``reserved``
    adds names to the always-reserved builtin Action and lifecycle names. Catalog
    assembly uses the returned snapshot for both switches and registration.
    """
    home = AgentHome.from_env(required=False) if home is None else home
    if home is None:
        return LearningActions()
    if not isinstance(home, AgentHome):
        home = AgentHome(Path(home))
    root = home.directory("learning")
    target = home.file("learning", "actions.json")
    if not target.exists():
        return LearningActions()
    if not target.is_file():
        raise ValueError(f"learning configuration is not a file: {target}")
    try:
        data = json.loads(target.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"cannot read learning configuration {target}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{target} must contain a JSON object")
    extra = set(data) - {"modules", "default", "tools"}
    if extra:
        raise ValueError(f"{target} has unsupported keys: {', '.join(sorted(extra))}")
    modules, default, switches = data.get("modules", []), data.get("default", True), data.get("tools", {})
    if not isinstance(modules, list):
        raise ValueError('learning "modules" must be an array')
    if not isinstance(default, bool):
        raise ValueError('learning "default" must be true or false')
    if not isinstance(switches, dict) or any(not isinstance(v, bool) for v in switches.values()):
        raise ValueError('learning "tools" must map names to booleans')
    paths = [_module_path(root, name) for name in modules]
    if len(paths) != len(set(paths)):
        raise ValueError("duplicate learning module path")
    from ra2yr_agent.actions import ACTION_NAMES
    from ra2yr_agent.mcp.catalog import LIFECYCLE_NAMES

    names = set(ACTION_NAMES | LIFECYCLE_NAMES)
    if reserved is not None:
        names.update(reserved)
    actions: list[Action] = []
    for path in paths:
        for action in _load_module(path):
            if action.name in names:
                raise ValueError(f"duplicate Action name: {action.name}")
            names.add(action.name)
            actions.append(action)
    extension_names = {action.name for action in actions}
    unknown = sorted(set(switches) - extension_names)
    if unknown:
        raise ValueError("unknown extension name(s): " + ", ".join(unknown))
    enabled = frozenset(name for name in extension_names if switches.get(name, default))
    return LearningActions(tuple(actions), enabled, frozenset(extension_names - enabled), str(target))


def validate_learning_actions(home: AgentHome | Path | None = None, *,
                              reserved: Iterable[str] | None = None) -> LearningActions:
    """Offline validation entry point, returning the same fully checked snapshot."""
    return load_learning_actions(home, reserved=reserved)
