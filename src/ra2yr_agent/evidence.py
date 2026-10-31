"""Bounded, read-only evidence collection with explicit HOME-owned outputs."""
from __future__ import annotations

from datetime import datetime, timezone
import time
import hashlib
import json
from pathlib import Path
import os
import re
import stat
from typing import Any
import uuid

from .paths import AgentHome, StorageError, validate_application_write

MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILES = 64
MAX_TREE_ENTRIES = 10000
EVENT_FIELDS = frozenset({"schema_version", "wall_time", "mono_ns", "run_id", "seat",
                         "process_id", "instance_id", "build_id", "trace_id", "component",
                         "phase", "command", "command_id", "queue_id", "frame", "result",
                         "error_code", "duration_ms", "completion_unknown", "exit_code",
                         "signal", "dropped", "count", "port", "request_id"})
_SAFE_VALUE = re.compile(r"[A-Za-z0-9_.:+TZ-]{0,128}\Z")



def prune_plan(home: AgentHome, older_than_days: float) -> dict[str, Any]:
    """Runs whose newest log file is older than the threshold; nothing is deleted."""
    if not older_than_days > 0:
        raise ValueError("older_than_days must be positive")
    root = home.directory("logs")
    if not root.exists():
        return {"candidates": [], "bytes": 0, "threshold_days": older_than_days}
    cutoff = time.time() - older_than_days * 86400
    candidates: list[dict[str, Any]] = []
    total = 0
    for entry in sorted(root.iterdir()):
        if entry.is_symlink():
            raise ValueError(f"refusing to prune through a symbolic link: {entry}")
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        newest, size, files = 0.0, 0, []
        for directory, dirs, names in os.walk(entry, followlinks=False):
            if any((Path(directory) / name).is_symlink() for name in dirs):
                raise ValueError(f"refusing to prune through a symbolic link under {entry}")
            for name in names:
                path = Path(directory) / name
                if path.is_symlink():
                    raise ValueError(f"refusing to prune a symbolic link: {path}")
                newest = max(newest, path.stat().st_mtime)
                if re.fullmatch(r"(?:python|host|engine)\.jsonl(?:\.[1-9][0-9]?)?", name):
                    size += path.stat().st_size
                    files.append(path)
        if newest and newest < cutoff:
            candidates.append({"run": entry.name, "bytes": size,
                               "newest": datetime.fromtimestamp(newest, timezone.utc).isoformat(),
                               "files": len(files)})
            total += size
    return {"candidates": candidates, "bytes": total, "threshold_days": older_than_days}


def prune(home: AgentHome, older_than_days: float) -> dict[str, Any]:
    """Delete only planned runs; callers must obtain explicit confirmation first."""
    plan = prune_plan(home, older_than_days)
    root = home.directory("logs")
    removed, errors = [], []
    for row in plan["candidates"]:
        entry = root / row["run"]
        try:
            for directory, dirs, names in os.walk(entry, topdown=False, followlinks=False):
                for name in names:
                    path = Path(directory) / name
                    if re.fullmatch(r"(?:python|host|engine)\.jsonl(?:\.[1-9][0-9]?)?", name):
                        path.unlink()
                for name in dirs:
                    path = Path(directory) / name
                    if path.is_symlink():
                        raise ValueError(f"symbolic link appeared during prune: {path}")
                Path(directory).rmdir()
            removed.append(row["run"])
        except OSError as exc:
            errors.append({"run": row["run"], "error_code": type(exc).__name__})
    return {"removed": removed, "errors": errors, "bytes": plan["bytes"]}

def read_limited(path: Path, limit: int = MAX_FILE_BYTES) -> bytes:
    """Refuse nonregular inputs and symlinks, and never read an unbounded file."""
    for part in (*reversed(path.absolute().parents), path.absolute()):
        if part.is_symlink():
            raise ValueError("evidence inputs must not traverse symbolic links")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("evidence input exceeds file limit or is not a regular file")
        data = source.read(limit + 1)
    if len(data) > limit:
        raise ValueError("evidence input grew beyond the size limit")
    return data


def _logs(root: Path) -> list[Path]:
    if not root.exists():
        return []
    if root.is_symlink() or not root.is_dir():
        raise StorageError("log root must be a regular directory")
    found, entries = [], 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not (Path(directory) / d).is_symlink())
        entries += len(dirs)
        if entries > MAX_TREE_ENTRIES:
            raise ValueError("log tree entry limit exceeded")
        for name in sorted(files):
            entries += 1
            if entries > MAX_TREE_ENTRIES:
                raise ValueError("log tree entry limit exceeded")
            path = Path(directory) / name
            if re.fullmatch(r"(?:python|host|engine)\.jsonl(?:\.[1-9][0-9]?)?", name) and not path.is_symlink():
                found.append(path)
                if len(found) >= MAX_FILES:
                    return found
    return found


def sanitize_events(data: bytes) -> tuple[bytes, int]:
    rows, rejected = [], 0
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
        cleaned = {}
        for key, value in event.items():
            if key not in EVENT_FIELDS:
                continue
            if value is None or type(value) in (bool, int):
                cleaned[key] = value
            elif isinstance(value, str) and _SAFE_VALUE.fullmatch(value):
                cleaned[key] = value
            elif type(value) is float and value == value and abs(value) < 1e15:
                cleaned[key] = value
        rows.append(json.dumps(cleaned, ensure_ascii=True, allow_nan=False, separators=(",", ":")))
    return (("\n".join(rows) + "\n") if rows else "").encode(), rejected


def diagnose(home: AgentHome | None, targets: list[Path] | None = None) -> dict[str, Any]:
    """Report stored evidence only; no socket, process query or startup occurs."""
    result: dict[str, Any] = {"mode": "stored_evidence", "current_process_state": "unknown",
                              "home_configured": home is not None, "logs": [], "seats": []}
    if home is not None:
        for path in _logs(home.directory("logs")):
            try:
                raw = read_limited(path)
                safe, rejected = sanitize_events(raw)
                rows = safe.splitlines()
                last = json.loads(rows[-1]) if rows else None
                result["logs"].append({"relative_path": str(path.relative_to(home.root)),
                                       "size_bytes": len(raw), "last_record": last,
                                       "rejected_records": rejected})
            except (OSError, ValueError) as exc:
                result["logs"].append({"relative_path": str(path.relative_to(home.root)),
                                       "error_code": type(exc).__name__})
    for index, target in enumerate(targets or []):
        seat: dict[str, Any] = {"seat": index, "builds": {}, "crash_report_present": False,
                                "sync_files": [], "state": "historical_or_unknown"}
        for name in ("gamemd-spawn-ra2yrcpp.exe", "libra2yrcpp.dll"):
            try:
                data = read_limited(target / name)
                seat["builds"][name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            except (OSError, ValueError) as exc:
                seat["builds"][name] = {"error_code": type(exc).__name__}
        seat["crash_report_present"] = (target / "EXCEPT_CNCNET.TXT").is_file()
        try:
            for count, path in enumerate(target.iterdir()):
                if count >= MAX_TREE_ENTRIES:
                    seat["scan_truncated"] = True
                    break
                if re.fullmatch(r"SYNC[^/\\]*\.(?:TXT|txt)", path.name) and not path.is_symlink():
                    seat["sync_files"].append(path.name)
                    if len(seat["sync_files"]) >= MAX_FILES:
                        seat["scan_truncated"] = True
                        break
        except OSError:
            seat["scan_error"] = "unreadable_directory"
        result["seats"].append(seat)
    return result


def collect(home: AgentHome, targets: list[Path] | None = None, *, include_raw: bool = False) -> dict[str, Any]:
    """Create a new bundle, retaining partial evidence and item errors on failure.

    Raw game reports require opt-in: their contents are not guaranteed private.
    Full configuration documents and session chat are never copied.
    """
    root = home.directory("diagnostics", create=True)
    bundle = root / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:12])
    validate_application_write(bundle, env={"RA2YR_AGENT_HOME": str(home.root)})
    bundle.mkdir(mode=0o700)
    summary = diagnose(home, targets)
    manifest: dict[str, Any] = {"format": 1, "mode": "stored_evidence", "include_raw": include_raw,
                                "summary": summary, "files": [], "errors": []}
    inputs: list[tuple[str, Path, bool]] = []
    for path in _logs(home.directory("logs")):
        inputs.append((f"logs/{path.relative_to(home.directory('logs'))}", path, True))
    if include_raw:
        for index, target in enumerate(targets or []):
            names = ["EXCEPT_CNCNET.TXT", "ra2yrcpp.log"]
            names.extend(summary["seats"][index]["sync_files"])
            inputs.extend((f"seat-{index}/{name}", target / name, False) for name in names)
    total = 0
    for name, source, sanitize in inputs[:MAX_FILES]:
        try:
            data = read_limited(source)
            rejected = 0
            if sanitize:
                data, rejected = sanitize_events(data)
            if total + len(data) > MAX_TOTAL_BYTES:
                raise ValueError("evidence total size limit exceeded")
            destination = bundle / name
            validate_application_write(destination, env={"RA2YR_AGENT_HOME": str(home.root)})
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with destination.open("xb") as output:
                output.write(data)
            total += len(data)
            manifest["files"].append({"path": name, "size_bytes": len(data),
                                      "sha256": hashlib.sha256(data).hexdigest(),
                                      "sanitized": sanitize, "rejected_records": rejected})
        except (OSError, ValueError) as exc:
            manifest["errors"].append({"path": name, "error_code": type(exc).__name__})
    if len(inputs) > MAX_FILES:
        manifest["errors"].append({"error_code": "file_count_limit"})
    manifest["complete"] = not manifest["errors"]
    with (bundle / "manifest.json").open("x", encoding="utf-8") as output:
        json.dump(manifest, output, ensure_ascii=True, indent=2)
        output.write("\n")
    return {"directory": str(bundle), "complete": manifest["complete"], "files": len(manifest["files"]),
            "errors": manifest["errors"]}
