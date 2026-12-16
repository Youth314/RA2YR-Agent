#!/usr/bin/env python3
"""Initialize one long-lived battle-agent workspace.

The workspace is a plain directory the person creates and owns: a DSH session
can use it as its working directory, and `game_python` treats `helpers/` as an
importable module directory. Nothing in it is match-specific, so the directory
can be copied, archived or moved between machines.
"""

from __future__ import annotations

import argparse
import json
import sys
from importlib.resources import files
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

MARKER = ".ra2yr-workspace.json"
SCHEMA = 1
TEMPLATE_VERSION = "2026-12-15.2"


def template_text() -> str:
    """The packaged AGENTS.md template, kept out of the repo's own instructions."""
    return files("ra2yr_agent.prompts").joinpath(
        "workspace/AGENTS.template.md").read_text(encoding="utf-8")


def connect_entry_text() -> str:
    """The packaged starter for the file connect_seat runs automatically."""
    return files("ra2yr_agent.prompts").joinpath(
        "workspace/on_connect_seat.py").read_text(encoding="utf-8")


def _entries(directory: Path) -> list[Path]:
    return sorted(directory.iterdir(), key=lambda item: item.name)


def initialize(directory: Path, *, update: bool = False) -> Path:
    """Create or refresh one workspace; existing agent files are never replaced."""
    target = Path(directory).expanduser()
    if target.exists() and not target.is_dir():
        raise ValueError(f"not a directory: {target}")
    marker = target / MARKER
    if target.exists():
        entries = _entries(target)
        if entries:
            if not update:
                raise ValueError(
                    f"directory is not empty: {target}; use --update for an initialized workspace")
            if not marker.is_file():
                raise ValueError(
                    f"directory is not an initialized workspace: {target}")
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise ValueError(f"unreadable workspace marker: {marker}") from error
            if data.get("schema") != SCHEMA:
                raise ValueError(f"unsupported workspace marker in {marker}")
    target.mkdir(parents=True, exist_ok=True)
    (target / "notes").mkdir(exist_ok=True)
    (target / "helpers").mkdir(exist_ok=True)
    agents = target / "AGENTS.md"
    if not agents.exists():
        agents.write_text(template_text(), encoding="utf-8")
    connect_entry = target / "on_connect_seat.py"
    if not connect_entry.exists():
        connect_entry.write_text(connect_entry_text(), encoding="utf-8")
    marker.write_text(
        json.dumps({"schema": SCHEMA, "template": TEMPLATE_VERSION},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return target


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path,
                        help="empty directory to initialize, or an initialized one to update")
    parser.add_argument("--update", action="store_true",
                        help="refresh the marker of an initialized workspace without touching AGENTS.md")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        target = initialize(args.directory, update=args.update)
    except ValueError as error:
        print(f"new_workspace failed: {error}", file=sys.stderr)
        return 1
    print(f"{'Updated' if args.update else 'Initialized'}: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
