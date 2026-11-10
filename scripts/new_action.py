#!/usr/bin/env python3
"""Generate one disabled learning Action without modifying the main project."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.learning.actions import load_learning_actions, validate_action  # noqa: E402
from ra2yr_agent.actions.loader import ACTIONS_DIR, CONFIG_NAME, LEARNING_DIR  # noqa: E402
from ra2yr_agent.learning.workspace import MARKER, checked_path  # noqa: E402
from ra2yr_agent.paths import AgentHome  # noqa: E402
from ra2yr_agent.actions import ACTION_NAMES, Action  # noqa: E402
from ra2yr_agent.mcp.catalog import LIFECYCLE_NAMES  # noqa: E402

NAME = re.compile(r"^[a-z][a-z0-9_]*$")
SCALARS = {"str": "string", "string": "string", "int": "integer", "integer": "integer",
           "number": "number", "boolean": "boolean"}


def parse_type(spec: str) -> dict:
    if spec.startswith("enum:"):
        values = [part.strip() for part in spec[5:].split("|")]
        if not all(values) or len(set(values)) != len(values):
            raise ValueError("enum members must be nonempty and unique")
        return {"type": "string", "enum": values}
    if spec.endswith("[]") and spec[:-2] in {"str", "string", "int", "integer"}:
        return {"type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"type": SCALARS[spec[:-2]]}}
    if spec not in SCALARS:
        raise ValueError(f"unsupported parameter type: {spec}")
    return {"type": SCALARS[spec]}


def parse_param(raw: str) -> tuple[str, dict]:
    head, equals, description = raw.partition("=")
    name, colon, spec = head.partition(":")
    if not equals or not colon or not NAME.fullmatch(name) or not description.strip():
        raise ValueError("parameters use NAME:TYPE=description")
    return name, {**parse_type(spec.strip()), "description": description.strip()}


def home_for_root(root: Path) -> AgentHome:
    home = AgentHome(root.parent)
    if not root.is_absolute() or root != home.directory("learning"):
        raise ValueError("--learning-root must be the absolute HOME/learning directory")
    marker = checked_path(root, MARKER)
    if not marker.is_file() or json.loads(marker.read_text()) != {"schema": 1}:
        raise ValueError("initialize the managed learning repository first: setup.py init-learning")
    return home


def generate(root: Path, name: str, description: str, params: list[str], optional: list[str]) -> Path:
    home = home_for_root(root)
    if not NAME.fullmatch(name) or not description.strip():
        raise ValueError("name must be snake_case and description must be nonempty")
    entries = [parse_param(raw) for raw in params]
    names = [key for key, _ in entries]
    if len(names) != len(set(names)) or set(optional) - set(names):
        raise ValueError("duplicate parameters or unknown --optional parameter")
    existing = load_learning_actions(home)
    if name in ACTION_NAMES | LIFECYCLE_NAMES | {item.name for item in existing.actions}:
        raise ValueError(f"Action name already exists: {name}")
    actions_root = home.root / LEARNING_DIR / ACTIONS_DIR
    if actions_root.is_symlink():
        raise ValueError(f"refusing to write through a symlinked Action root: {actions_root}")
    manifest_path = home.root / LEARNING_DIR / CONFIG_NAME
    if manifest_path.is_symlink():
        raise ValueError(f"refusing to replace a symlinked manifest: {manifest_path}")
    destination = actions_root / f"{name}.py"
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"refusing to overwrite: {destination}")
    schema = {"type": "object", "properties": dict(entries),
              "required": [key for key in names if key not in optional], "additionalProperties": False}
    validate_action(Action(name=name, description=description.strip(), input_schema=schema,
                           invoke=lambda port, arguments: None))
    if destination.parent.is_symlink():
        raise ValueError(f"refusing to write through a symlinked directory: {destination.parent}")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest = (json.loads(manifest_path.read_text(encoding="utf-8"))
                if manifest_path.exists() else {})
    source = ("from ra2yr_agent.actions.base import Action\n\n\n"
              "def invoke(port, arguments):\n"
              "    raise NotImplementedError('Implement this Action and add offline tests before enabling it')\n\n\n"
              f"ACTION = Action(name={name!r}, description={description.strip()!r},\n"
              f"                input_schema={schema!r}, invoke=invoke)\n")
    manifest.setdefault("default", True)
    manifest.setdefault("modules", [])
    relative = destination.relative_to(actions_root).as_posix()
    if relative not in manifest["modules"]:
        manifest["modules"].append(relative)
    manifest.setdefault("tools", {})[name] = False
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as stream:
        stream.write(source)
    created = destination.stat()
    temporary = manifest_path.parent / f".actions-{uuid4().hex}.json"
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, manifest_path)
    except BaseException:
        # Roll back only the exclusive file this invocation created. Preserve it
        # if another editor has since changed or replaced it.
        if not destination.is_symlink() and destination.is_file():
            current = destination.stat()
            if ((current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
                    == (created.st_dev, created.st_ino, created.st_size, created.st_mtime_ns)
                    and destination.read_text(encoding="utf-8") == source):
                destination.unlink()
        raise
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--learning-root", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--param", action="append", default=[], help="NAME:TYPE=description; types: str/int/number/boolean/int[]/str[]/enum:a|b")
    parser.add_argument("--optional", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        target = generate(args.learning_root, args.name, args.description, args.param, args.optional)
    except (OSError, ValueError, ImportError) as exc:
        print(f"Action generation failed: {exc}", file=sys.stderr)
        return 1
    print(f"Created {target}; registered disabled. Implement, test, then enable it in actions.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
