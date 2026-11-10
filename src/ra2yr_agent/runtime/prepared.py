"""Read one prepared seat's identity without trusting stale registry state.

The preparation script owns the files; the match registry only needs a small
snapshot to notice that a directory was rewritten.  ``prepare_state`` already
carries the configuration fingerprint when the settings page prepared it, and
the manifest's file hashes cover the generated files.  Missing or older
manifests still produce a usable snapshot: the comparison then falls back to
the instance description and the actual file hashes.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ra2yr_agent.runtime.instance import read_instance

MANIFEST_NAME = "game-runtime-manifest.json"
#: Small generated files that identify a prepared seat and can be checked often.
GENERATED_FILES = ("spawn.ini", "spawnmap.ini", "instance.json", "ra2yrcpp.json")
#: Engine copies whose manifest mismatch means a prepare run did not finish.
ENGINE_FILES = ("libra2yrcpp.dll", "ra2yrcppcli.exe")
TRACKED_FILES = (*GENERATED_FILES, *ENGINE_FILES)
#: Manifest fields that identify the inputs when no prepare-state fingerprint exists.
PROVENANCE_FIELDS = ("source_fingerprint", "project_revision", "project_dirty",
                     "spawner_archive_sha256", "display")


def _digest(path: Path) -> str | None:
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def _manifest(directory: Path) -> dict[str, Any]:
    try:
        data = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _recorded_files(manifest: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    entries = manifest.get("files")
    if not isinstance(entries, list):
        return result
    for entry in entries:
        if (isinstance(entry, dict) and isinstance(entry.get("file"), str)
                and isinstance(entry.get("sha256"), str)):
            result[entry["file"]] = entry["sha256"]
    return result


def _fingerprint(manifest: dict[str, Any]) -> str | None:
    state = manifest.get("prepare_state")
    if not isinstance(state, dict):
        return None
    value = state.get("fingerprint")
    return value if isinstance(value, str) and value else None


def _provenance(manifest: dict[str, Any]) -> tuple[str, ...]:
    values = []
    for field in PROVENANCE_FIELDS:
        value = manifest.get(field)
        values.append(json.dumps(value, ensure_ascii=False, sort_keys=True)
                      if isinstance(value, (dict, list)) else str(value or ""))
    return tuple(values)


@dataclass(frozen=True)
class PreparedSnapshot:
    """A compact identity of one prepared directory at one point in time."""

    fingerprint: str | None
    seat: int
    name: str
    port: int
    udp_port: int | None
    player_count: int | None
    seats: tuple[str, ...]
    files: tuple[tuple[str, str | None], ...]
    provenance: tuple[str, ...]
    #: Generated files whose bytes no longer match the manifest.
    stale: tuple[str, ...]

    def configuration_changed(self, other: "PreparedSnapshot") -> bool:
        """Whether the configuration that produced the directory changed."""
        if self.fingerprint is None or other.fingerprint is None:
            # A missing prepare-state is normal for CLI-prepared directories.
            # Appearing or disappearing is itself a change; otherwise use the
            # recorded inputs as the best available identity.
            return self.fingerprint != other.fingerprint or self.provenance != other.provenance
        return self.fingerprint != other.fingerprint

    def seat_changed(self, other: "PreparedSnapshot") -> bool:
        return (self.seat, self.name, self.port, self.udp_port,
                self.player_count, self.seats) != (
                    other.seat, other.name, other.port, other.udp_port,
                    other.player_count, other.seats)

    def files_changed(self, other: "PreparedSnapshot") -> bool:
        return self.files != other.files

    def generated_files_changed(self, other: "PreparedSnapshot") -> bool:
        return self._selected_files(GENERATED_FILES) != other._selected_files(GENERATED_FILES)

    def engine_files_changed(self, other: "PreparedSnapshot") -> bool:
        return self._selected_files(ENGINE_FILES) != other._selected_files(ENGINE_FILES)

    def _selected_files(self, names: tuple[str, ...]) -> tuple[tuple[str, str | None], ...]:
        wanted = set(names)
        return tuple(item for item in self.files if item[0] in wanted)


def read_prepared(directory: Path | str) -> PreparedSnapshot:
    """Read one prepared directory; ``read_instance`` supplies the seat fields.

    Raises the runtime ``GameProcessError`` when the directory is not prepared;
    callers that speak MCP turn that into their own match error.
    """
    target = Path(directory)
    manifest = _manifest(target)
    recorded = _recorded_files(manifest)
    files: list[tuple[str, str | None]] = []
    stale: list[str] = []
    for name in TRACKED_FILES:
        actual = _digest(target / name)
        files.append((name, actual))
        recorded_hash = recorded.get(name)
        if recorded_hash is not None and actual != recorded_hash:
            stale.append(name)
    info = read_instance(target)
    return PreparedSnapshot(
        fingerprint=_fingerprint(manifest),
        seat=int(info["seat"]),
        name=str(info["name"]),
        port=int(info["port"]),
        udp_port=info.get("udp_port"),
        player_count=info.get("player_count"),
        seats=tuple(info.get("seats") or ()),
        files=tuple(files),
        provenance=_provenance(manifest),
        stale=tuple(stale),
    )
