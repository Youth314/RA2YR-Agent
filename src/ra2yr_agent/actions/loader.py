"""File-based loader for the packaged default Actions.

A module is a Python file that exports ``ACTION`` or ``ACTIONS``. Only the
packaged directory is scanned: agent workspaces carry scripts for
``game_python``, not Action modules.
"""

from __future__ import annotations

import inspect
import re
import sys
import types
import uuid
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.validation import with_schema_validation

#: Packaged defaults.
DEFAULT_ROOT = Path(__file__).resolve().parent / "default"


@dataclass(frozen=True)
class LoadedActions:
    actions: tuple[Action, ...] = ()


def action_id(action: Action) -> str:
    """Stable identity; extensions may add ``id`` before the dataclass does."""
    value = getattr(action, "id", "")
    return value if isinstance(value, str) and value else action.name


def _chinese_text(value: Any, context: str) -> None:
    if (not isinstance(value, str) or not value.strip()
            or re.search(r"[\u3400-\u9fff]", value) is None):
        raise ValueError(f"{context} must be a nonblank Chinese description")


def validate_action(action: Action) -> Action:
    """Validate one module export and wrap its schema validator."""
    if not isinstance(action, Action):
        raise ValueError("Action module exports must contain only Action instances")
    if not isinstance(action.name, str) or re.fullmatch(r"[a-z][a-z0-9_]*", action.name) is None:
        raise ValueError("Action name must be snake_case")
    if action.exposes_tool:
        _chinese_text(action.description, f"Action {action.name}")
    elif not isinstance(action.description, str):
        raise ValueError(f"Action {action.name} description must be a string")
    if not isinstance(action.id, str) or (action.id and re.fullmatch(
            r"[a-z][a-z0-9_.-]*", action.id) is None):
        raise ValueError(f"Action {action.name} id must be a lowercase identifier")
    for name in ("validate", "invoke", "on_event"):
        callback = getattr(action, name)
        candidates = (callback, getattr(callback, "__call__", None))
        if any(inspect.iscoroutinefunction(value) or inspect.isasyncgenfunction(value)
               or inspect.isgeneratorfunction(value) for value in candidates):
            raise ValueError(f"Action {action.name} {name} must be a synchronous callback")
    if action.validate is not None and not callable(action.validate):
        raise ValueError(f"Action {action.name} validate must be callable")
    if action.run is not None and not inspect.iscoroutinefunction(action.run):
        raise ValueError(f"Action {action.name} run must be an async function")
    if action.invoke is not None and action.run is not None:
        raise ValueError(f"Action {action.name} must use either invoke or run, not both")
    if ((action.input_schema is None) != (action.invoke is None and action.run is None)
            or (action.invoke is not None and not callable(action.invoke))):
        raise ValueError(f"Action {action.name} must pair input_schema with invoke or run")
    if action.background and not action.exposes_tool:
        raise ValueError(f"Action {action.name} is background but is not a tool")
    if not isinstance(action.background, bool) or not isinstance(action.multi_instance, bool):
        raise ValueError(f"Action {action.name} background/multi_instance must be boolean")
    if not isinstance(action.requires_game, bool):
        raise ValueError(f"Action {action.name} requires_game must be boolean")
    if (not isinstance(action.provides, tuple) or not isinstance(action.requires, tuple)
            or any(not isinstance(value, str) for value in action.provides + action.requires)):
        raise ValueError(f"Action {action.name} provides/requires must be string tuples")
    if (not isinstance(action.events, tuple)
            or any(not isinstance(event, str) or not event.strip() for event in action.events)
            or (action.events and action.on_event is None and action.run is None)
            or (action.on_event is not None and action.run is not None)
            or (action.on_event is not None and not callable(action.on_event))):
        raise ValueError(f"Action {action.name} must pair events with callable on_event or async run")
    if not action.exposes_tool and not action.handles_events:
        raise ValueError(f"Action {action.name} is neither a tool nor an event handler")
    wrapped = with_schema_validation(action)
    if action.exposes_tool:
        if action.input_schema.get("type") != "object":
            raise ValueError(f"Action {action.name} input_schema must have type object")
        for name, schema in action.input_schema.get("properties", {}).items():
            _chinese_text(schema.get("description"), f"parameter {action.name}.{name}")
    return wrapped


def _exported_actions(module: Any, label: str) -> tuple[Action, ...]:
    has_action = hasattr(module, "ACTION")
    has_actions = hasattr(module, "ACTIONS")
    if not has_action and not has_actions:
        raise ValueError(f"{label} must export ACTION or ACTIONS")
    exported = module.ACTIONS if has_actions else (module.ACTION,)
    if not isinstance(exported, (tuple, list)) or not exported:
        raise ValueError(f"{label} ACTIONS must be a nonempty list or tuple")
    if has_action and has_actions and not any(module.ACTION is item for item in exported):
        raise ValueError(f"{label} ACTION must be included in ACTIONS")
    return tuple(validate_action(action) for action in exported)


def _load_module(path) -> tuple[Action, ...]:
    name = f"_ra2yr_action_{uuid.uuid4().hex}"
    module = types.ModuleType(name)
    module.__file__ = str(path)
    sys.modules[name] = module
    try:
        # Compile source directly: never create bytecode in the actions tree and
        # never reuse an import cache after an edit.
        exec(compile(path.read_bytes(), str(path), "exec"), module.__dict__)
        return _exported_actions(module, str(path))
    except Exception as exc:
        raise ValueError(f"cannot load Action module {path}: {exc}") from exc
    finally:
        sys.modules.pop(name, None)


def _package_modules() -> list[tuple[str, object]]:
    """Walk the packaged defaults through importlib.resources (works in wheels/zips)."""
    root = files("ra2yr_agent.actions").joinpath("default")
    found: list[tuple[str, object]] = []

    def walk(node, prefix: str) -> None:
        for item in node.iterdir():
            if item.is_dir():
                walk(item, prefix + item.name + "/")
            elif item.name.endswith(".py"):
                found.append((prefix + item.name, item))

    walk(root, "")
    return sorted(found, key=lambda item: item[0])


def _read_config(path: Path | None) -> tuple[bool, dict[str, bool], list[str], str | None]:
    if path is None or not path.exists():
        return True, {}, [], None
    _no_symlinks(path)
    if not path.is_file():
        raise ValueError(f"Action configuration is not a file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"cannot read Action configuration {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    extra = set(data) - {"default", "tools", "modules"}
    if extra:
        raise ValueError(f"{path} has unsupported keys: {', '.join(sorted(extra))}")
    default = data.get("default", True)
    if not isinstance(default, bool):
        raise ValueError(f'"default" in {path} must be true or false')
    switches = data.get("tools", {})
    if not isinstance(switches, dict) or any(not isinstance(value, bool)
                                             for value in switches.values()):
        raise ValueError(f'"tools" in {path} must map ids to booleans')
    modules = data.get("modules", [])
    if (not isinstance(modules, list)
            or any(not isinstance(value, str) or not value.strip() for value in modules)):
        raise ValueError(f'"modules" in {path} must be a list of relative .py paths')
    if len(set(modules)) != len(modules):
        raise ValueError(f'"modules" in {path} must not contain duplicates')
    return default, switches, modules, str(path)


def load_actions() -> LoadedActions:
    """Load the packaged default Action modules."""
    actions: list[Action] = []
    seen_ids: set[str] = set()
    for _relative, node in _package_modules():
        for action in _load_module(node):
            identity = action_id(action)
            if identity in seen_ids:
                raise ValueError(f"duplicate Action id: {identity}")
            seen_ids.add(identity)
            actions.append(action)
    tool_names: set[str] = set()
    action_names: set[str] = set()
    for action in actions:
        if action.name in action_names:
            raise ValueError(f"duplicate Action name: {action.name}")
        action_names.add(action.name)
        if action.exposes_tool:
            if action.name in tool_names:
                raise ValueError(f"duplicate tool name: {action.name}")
            tool_names.add(action.name)
    return LoadedActions(tuple(actions))


__all__ = ["DEFAULT_ROOT", "LoadedActions", "action_id", "load_actions",
           "validate_action"]
