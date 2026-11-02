"""Cross-seat consistency of the directories one match plays from.

Every seat loads its own ``spawn.ini`` and map file, so a match only works when
the shared match parameters agree, the map and engine are the same bytes, and
each seat points at the other seats' ports. Preparation produces that state from
one configuration; this check proves a directory set still holds it after
separate runs, manual edits or a partial update.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

#: Per-seat identity fields in spawn.ini; everything else in the section agrees.
SETTINGS_IDENTITY = ("Name", "Side", "Color", "Port")
#: Identity fields inside the `[OtherN]` sections each seat writes for the rest.
OTHER_IDENTITY = ("Name", "Side", "Color", "Port")
#: Files every seat plays from and that therefore must be identical bytes.
SHARED_FILES = ("spawnmap.ini", "libra2yrcpp.dll")
#: Files every seat describes itself with.
SEAT_FILES = ("spawn.ini", "instance.json", "ra2yrcpp.json")


def _digest(path):
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None


def _int(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def read_spawn_ini(path):
    """Parse one generated spawn.ini into section -> key -> value."""
    sections, section = {}, None
    for raw in Path(path).read_text(encoding="latin-1", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            sections.setdefault(section, {})
            continue
        if section is None or "=" not in line:
            continue
        key, _, value = line.partition("=")
        sections[section][key.strip()] = value.strip()
    return sections


def _shared(sections):
    """The match-wide part of spawn.ini: every section without its identity fields."""
    shared = {}
    for name, values in sections.items():
        if name == "Settings":
            identity = SETTINGS_IDENTITY
        elif name.startswith("Other"):
            identity = OTHER_IDENTITY
        else:
            identity = ()
        shared[name] = {key: value for key, value in values.items() if key not in identity}
    return shared


def _read_probe(directory):
    try:
        data = json.loads((directory / "ra2yrcpp.json").read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return _int(data.get("port")) if isinstance(data, dict) else None


def check_match(directories):
    """Every reason these prepared directories cannot play one match."""
    directories = [Path(directory) for directory in directories]
    problems = []
    for directory in directories:
        for name in (*SEAT_FILES, *SHARED_FILES):
            if not (directory / name).is_file():
                problems.append(f"{directory} is missing {name}")
    if problems:
        return problems

    seats = []
    for directory in directories:
        try:
            instance = json.loads((directory / "instance.json").read_text())
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            problems.append(f"{directory}: unreadable instance.json: {error}")
            continue
        if not isinstance(instance, dict):
            problems.append(f"{directory}: instance.json is not an object")
            continue
        spawn = read_spawn_ini(directory / "spawn.ini")
        seats.append({"directory": directory, "instance": instance, "spawn": spawn,
                      "settings": spawn.get("Settings", {})})
    if problems:
        return problems

    for name in SHARED_FILES:
        digests = {seat["directory"]: _digest(seat["directory"] / name) for seat in seats}
        if len(set(digests.values())) > 1:
            problems.append(f"seats do not share the same {name}")

    for seat in seats:
        directory, settings = seat["directory"], seat["settings"]
        if settings.get("Scenario") != "spawnmap.ini":
            problems.append(f"{directory}: spawn.ini does not load spawnmap.ini")
        udp = _int(settings.get("Port"))
        if udp is None or udp != _int(seat["instance"].get("udp_port")):
            problems.append(f"{directory}: instance.json UDP port disagrees with spawn.ini")
        if seat["instance"].get("name") != settings.get("Name"):
            problems.append(f"{directory}: instance.json name disagrees with spawn.ini")
        if _read_probe(directory) != _int(seat["instance"].get("port")):
            problems.append(f"{directory}: ra2yrcpp.json port disagrees with instance.json")

    counts = {_int(seat["instance"].get("player_count")) for seat in seats}
    if len(counts) > 1:
        problems.append("seat descriptions disagree on player_count")
    lists = {tuple(seat["instance"].get("seats") or ()) for seat in seats}
    if len(lists) > 1 or not all(seat["instance"].get("seats") for seat in seats):
        problems.append("seat descriptions disagree on the seat name list")
    indexes = [seat["instance"].get("seat") for seat in seats]
    if len(indexes) != len(set(indexes)):
        problems.append("two directories claim the same seat")

    if len(seats) > 1:
        reference = _shared(seats[0]["spawn"])
        for seat in seats[1:]:
            if _shared(seat["spawn"]) != reference:
                problems.append(f"{seat['directory']}: spawn.ini match settings differ "
                                "from the first seat")
        total = counts.pop() if len(counts) == 1 else None
        total = total if isinstance(total, int) and total > 0 else len(seats)
        expected = {(seat["settings"].get("Name"), seat["settings"].get("Port")) for seat in seats}
        for seat in seats:
            others = {name: values for name, values in seat["spawn"].items()
                      if name.startswith("Other")}
            mine = (seat["settings"].get("Name"), seat["settings"].get("Port"))
            referenced = {(values.get("Name"), values.get("Port")) for values in others.values()}
            if len(others) != total - 1:
                problems.append(f"{seat['directory']}: spawn.ini describes {len(others)} other "
                                f"seats, the match has {total}")
            if not expected - {mine} <= referenced:
                problems.append(f"{seat['directory']}: [OtherN] sections do not point at "
                                "the other seats")
            for name, values in others.items():
                if values.get("Ip") != "127.0.0.1":
                    problems.append(f"{seat['directory']}: {name} does not use the loopback address")
    return problems
