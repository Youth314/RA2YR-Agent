"""Single file-based loader for built-in and user Actions.

Both the packaged defaults and the application home use the same scanner: a
module is a Python file that exports ``ACTION`` or ``ACTIONS``. The packaged
directory is only the fallback when no home is given.
"""

from __future__ import annotations

import importlib
import inspect
import json
import re
import shutil
import sys
import types
import uuid
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path
from typing import Any

from ra2yr_agent.actions.base import Action
from ra2yr_agent.actions.validation import with_schema_validation
from ra2yr_agent.paths import AgentHome, _no_symlinks

#: Packaged defaults; the same files are seeded into the learning action tree.
DEFAULT_ROOT = Path(__file__).resolve().parent / "default"
#: Application-home layout: the learning repository owns the action tree.
LEARNING_DIR = "learning"
ACTIONS_DIR = "actions"
DEFAULT_DIR = "default"
CONFIG_NAME = "actions.json"


@dataclass(frozen=True)
class LoadedActions:
    actions: tuple[Action, ...] = ()
    #: Action ids enabled by ``actions.json``.
    enabled: frozenset[str] = frozenset()
    disabled: frozenset[str] = frozenset()
    source: str | None = None
    #: Ids loaded from user files outside ``default/``.
    extensions: frozenset[str] = frozenset()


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


def _manifest_path(base: Path, value: Any) -> tuple[Path, str]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Action modules must be nonempty relative paths")
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts or relative.suffix != ".py":
        raise ValueError(f"Action module must be a relative .py path: {value}")
    parts = relative.with_suffix("").parts
    if parts[0] == DEFAULT_DIR:
        raise ValueError("default/ is scanned automatically and cannot be registered")
    if any(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part) is None for part in parts):
        raise ValueError(f"Action module has an invalid Python module name: {value}")
    path = base / relative
    _no_symlinks(path)
    if not path.is_file():
        raise ValueError(f"registered Action module is missing: {path}")
    return path, ".".join(parts)


def _load_registered(base: Path, modules: list[str]) -> tuple[Action, ...]:
    if not modules:
        return ()
    selected = [_manifest_path(base, value) for value in modules]
    if len({module for _, module in selected}) != len(selected):
        raise ValueError("Action modules must not contain duplicates")
    package_root = str(base.parent)
    sys.path.insert(0, package_root)
    # Reload from disk: drop the user package and every submodule it imported.
    for name in [name for name in sys.modules
                 if name == "actions" or name.startswith("actions.")]:
        del sys.modules[name]
    importlib.invalidate_caches()
    found: list[Action] = []
    try:
        for _path, module_name in selected:
            try:
                module = importlib.import_module(f"actions.{module_name}")
            except Exception as exc:
                raise ValueError(f"cannot import Action module actions.{module_name}: {exc}") from exc
            found.extend(_exported_actions(module, f"actions.{module_name}"))
    finally:
        try:
            sys.path.remove(package_root)
        except ValueError:
            pass
    return tuple(found)


def _split_home(home: AgentHome | Path | None) -> Path | None:
    if home is None:
        return None
    if isinstance(home, AgentHome):
        return home.root
    return Path(home)


def _path_modules(root: Path, *, skip: tuple[str, ...] = ()) -> list[tuple[str, Path]]:
    if not root.is_dir():
        return []
    found = sorted(root.rglob("*.py"), key=lambda item: item.relative_to(root).as_posix())
    selected = []
    for path in found:
        relative = path.relative_to(root)
        if relative.name == "__init__.py":
            continue
        if relative.parts and relative.parts[0] in skip:
            continue
        _no_symlinks(path)
        selected.append((relative.as_posix(), path))
    return selected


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


def load_actions(home: AgentHome | Path | None = None) -> LoadedActions:
    """Load packaged defaults plus explicitly registered user Action modules.

    Defaults are scanned because they ship with the runtime. User Actions are
    imported only from ``actions.json``'s ``modules`` list, as members of the
    ordinary ``actions`` package, so helpers need no separate whitelist.
    """
    root = _split_home(home)
    if root is None:
        defaults = _package_modules()
        user_actions: tuple[Action, ...] = ()
        default, switches, source = True, {}, None
    else:
        learning = root / LEARNING_DIR
        base = learning / ACTIONS_DIR
        config_path = learning / CONFIG_NAME if (learning / CONFIG_NAME).exists() else None
        default, switches, modules, source = _read_config(config_path)
        # A home is authoritative: missing ``default`` means no packaged
        # fallback; run ``sync_actions`` to seed or refresh it.
        defaults = _path_modules(base / DEFAULT_DIR)
        user_actions = _load_registered(base, modules)

    actions: list[Action] = []
    extension_ids: set[str] = set()
    seen_ids: set[str] = set()
    for _relative, path in defaults:
        for action in _load_module(path):
            identity = action_id(action)
            if identity in seen_ids:
                raise ValueError(f"duplicate Action id: {identity}")
            seen_ids.add(identity)
            actions.append(action)
    for action in user_actions:
        identity = action_id(action)
        if identity in seen_ids:
            raise ValueError(f"duplicate Action id: {identity}")
        seen_ids.add(identity)
        actions.append(action)
        extension_ids.add(identity)
    unknown = sorted(set(switches) - seen_ids)
    if unknown:
        raise ValueError("unknown Action id(s): " + ", ".join(unknown))
    enabled = frozenset(identity for identity in seen_ids
                        if switches.get(identity, default))

    tool_names: set[str] = set()
    action_names: set[str] = set()
    for action in actions:
        identity = action_id(action)
        if identity not in enabled:
            continue
        if action.name in action_names:
            raise ValueError(f"duplicate enabled Action name: {action.name}")
        action_names.add(action.name)
        if action.exposes_tool:
            if action.name in tool_names:
                raise ValueError(f"duplicate enabled tool name: {action.name}")
            tool_names.add(action.name)

    return LoadedActions(tuple(actions), enabled, frozenset(seen_ids - enabled),
                         source, frozenset(extension_ids))


def _copy_defaults(destination: Path) -> None:
    """Copy packaged modules without assuming a source checkout on disk."""
    destination.mkdir(parents=True)
    for relative, node in _package_modules():
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(node.read_bytes())


def seed_defaults(home: AgentHome | Path) -> Path | None:
    """Copy packaged defaults into the learning tree; never overwrite them."""
    root = (Path(home.root if isinstance(home, AgentHome) else home)
            / LEARNING_DIR / ACTIONS_DIR)
    destination = root / DEFAULT_DIR
    if destination.exists():
        return None
    root.mkdir(parents=True, exist_ok=True)
    _copy_defaults(destination)
    return destination


def sync_defaults(home: AgentHome | Path) -> Path:
    """Replace only the learning tree's ``default/``; user Actions stay."""
    root = (Path(home.root if isinstance(home, AgentHome) else home)
            / LEARNING_DIR / ACTIONS_DIR)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / DEFAULT_DIR
    if destination.is_symlink():
        raise ValueError(f"refusing to replace a symlinked default directory: {destination}")
    temporary = root / f".default-{uuid.uuid4().hex}"
    backup = root / f".default-backup-{uuid.uuid4().hex}"
    try:
        _copy_defaults(temporary)
        if destination.exists():
            destination.replace(backup)
        temporary.replace(destination)
    except Exception:
        if not destination.exists() and backup.exists():
            backup.replace(destination)
        raise
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    return destination


__all__ = ["DEFAULT_ROOT", "LoadedActions", "action_id", "load_actions",
           "seed_defaults", "sync_defaults", "validate_action"]
