"""Per-process handoff: which match and seat a running game process belongs to.

The prepared directory describes a seat; this file describes one process
instance of that seat. It is written after the service port is known and is the
only record that survives an MCP restart, so a live game is never mistaken for a
new match.
"""

from __future__ import annotations

import json
import os
import secrets
import uuid
from pathlib import Path
from typing import Any

from . import process
from .instance import GameProcessError, target_directory

HANDOFF_NAME = "handoff.json"
SCHEMA = 1
STATUSES = ("starting", "ready", "stopped")


def new_seat_id() -> str:
    """One process instance; never derived from the reusable service port."""
    return "seat-" + secrets.token_hex(6)


def new_match_id() -> str:
    return "match-" + secrets.token_hex(16)


def path_for(target) -> Path:
    return Path(target) / HANDOFF_NAME


def validate(record: Any) -> None:
    """Reject a record that a later reader could misinterpret."""
    if not isinstance(record, dict):
        raise GameProcessError("handoff record must be a JSON object")
    required = {"schema", "match_id", "seat_id", "seat_index", "pid",
                "start_time", "port", "host", "status"}
    if not required <= set(record):
        raise GameProcessError(
            "handoff record is missing: " + ", ".join(sorted(required - set(record))))
    if record["schema"] != SCHEMA:
        raise GameProcessError(f"unsupported handoff schema: {record['schema']!r}")
    for field in ("match_id", "seat_id", "host", "status"):
        value = record[field]
        if not isinstance(value, str) or not value:
            raise GameProcessError(f"handoff {field} must be a nonempty string")
    if not record["seat_id"].startswith("seat-") or len(record["seat_id"]) != 17:
        raise GameProcessError(f"handoff seat_id is malformed: {record['seat_id']!r}")
    if record["status"] not in STATUSES:
        raise GameProcessError(f"handoff status is malformed: {record['status']!r}")
    for field, lower, upper in (("seat_index", 0, 1 << 16), ("pid", 1, 1 << 32),
                                ("port", 1, 65535)):
        value = record[field]
        if isinstance(value, bool) or not isinstance(value, int) or not lower <= value < upper:
            raise GameProcessError(f"handoff {field} is out of range: {value!r}")
    if not isinstance(record["start_time"], str):
        raise GameProcessError("handoff start_time must be a string")


def write(target, record: dict) -> None:
    """Replace the record atomically; a reader never sees half a JSON object."""
    validate(record)
    path = path_for(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.{uuid.uuid4().hex}.tmp")
    payload = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, path)
    except OSError as exc:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise GameProcessError(f"cannot write handoff {path}: {exc}") from exc


def read(target) -> dict | None:
    """Return the record, or None when this directory was never started."""
    path = path_for(target)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise GameProcessError(f"cannot read handoff {path}: {exc}") from exc
    validate(data)
    return data


def live(target, *, processes=None) -> dict | None:
    """The record only when its process is still the one it describes."""
    record = read(target)
    if record is None or record["status"] == "stopped":
        return None
    try:
        executable = target_directory({"target_dir": str(target)})[1]
        found = (processes or process.instance_processes)(executable)
    except Exception:  # noqa: BLE001 - an unreadable process list is not a live game
        return None
    for pid, created_at in found:
        if pid != record["pid"]:
            continue
        if record["start_time"] and created_at and record["start_time"] != created_at:
            continue
        return record
    return None


def mark_stopped(target, *, pid: int, start_time: str) -> None:
    """Keep the last identity for diagnostics; readers treat it as not live."""
    try:
        record = read(target)
    except GameProcessError:
        return
    if record is None or record["pid"] != pid:
        return
    if start_time and record["start_time"] and start_time != record["start_time"]:
        return
    record["status"] = "stopped"
    try:
        write(target, record)
    except GameProcessError:
        return
