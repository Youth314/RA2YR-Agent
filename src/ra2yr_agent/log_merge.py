"""Merge per-process JSONL evidence into one timeline; read-only by design."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Iterable

from .evidence import EVENT_FIELDS, MAX_FILE_BYTES, read_limited

MAX_RECORDS = 200_000
MAX_FILES = 256
_SAFE_VALUE = re.compile(r"[A-Za-z0-9_.:+TZ-]{0,128}\Z")


def log_files(root: Path) -> list[Path]:
    """Every owned JSONL fragment, without following links, in stable order."""
    if not root.is_dir() or root.is_symlink():
        raise ValueError("log root must be a regular directory")
    found: list[Path] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if not (Path(directory) / name).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if path.is_symlink():
                continue
            if re.fullmatch(r"(?:python|host|engine)\.jsonl(?:\.[1-9][0-9]?)?", name):
                found.append(path)
                if len(found) >= MAX_FILES:
                    return found
    return found


def _time_key(event: dict[str, Any]) -> tuple[str, int, str]:
    return (str(event.get("wall_time") or ""), int(event.get("mono_ns") or 0),
            str(event.get("component") or ""))


def load_events(files: Iterable[Path]) -> tuple[list[dict[str, Any]], int]:
    events: list[dict[str, Any]] = []
    rejected = 0
    for path in files:
        try:
            data = read_limited(path, MAX_FILE_BYTES)
        except (OSError, ValueError):
            rejected += 1
            continue
        for line in data.splitlines():
            if len(line) > 4096:
                rejected += 1
                continue
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                rejected += 1
                continue
            if not isinstance(event, dict) or event.get("schema_version") != 1:
                rejected += 1
                continue
            events.append({key: value for key, value in event.items() if key in EVENT_FIELDS})
            if len(events) >= MAX_RECORDS:
                return events, rejected
    return events, rejected


def merge(root: Path, *, component: str | None = None,
          trace_id: str | None = None) -> dict[str, Any]:
    """Return records ordered by wall clock with per-trace and per-component counts."""
    files = log_files(root)
    events, rejected = load_events(files)
    selected = [e for e in events
                if (component is None or e.get("component") == component)
                and (trace_id is None or e.get("trace_id") == trace_id)]
    selected.sort(key=_time_key)
    traces: dict[str, int] = {}
    components: dict[str, int] = {}
    for event in selected:
        components[str(event.get("component"))] = components.get(str(event.get("component")), 0) + 1
        token = event.get("trace_id")
        if token:
            traces[str(token)] = traces.get(str(token), 0) + 1
    first = _time_key(selected[0])[0] if selected else None
    last = _time_key(selected[-1])[0] if selected else None
    return {"records": selected, "files": len(files), "rejected": rejected,
            "components": components, "traces": traces,
            "first_wall_time": first, "last_wall_time": last}
