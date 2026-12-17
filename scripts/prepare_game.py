#!/usr/bin/env python3
"""Prepare a new isolated Windows game directory, or refresh an existing one."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor

if __package__:
    from . import game_display, vendor_sources
else:
    import game_display
    import vendor_sources

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from ra2yr_agent.runtime import process as game_process
from ra2yr_agent.runtime import affinity
from ra2yr_agent.runtime import platform as runtime_platform
from ra2yr_agent.runtime.instance import (DEFAULT_SERVICE_PORT, DEFAULT_UDP_PORT,
                                          match_instances, default_config_path)
from ra2yr_agent.spawn_schema import (COUNTRY_IDS, KIND_BOOL, KIND_INT, SPAWN_FIELDS,
                                      game_speed_level)

UPSTREAM = ROOT / "vendor/ra2yrcpp"
SPAWNER_ARCHIVE_SHA256 = "a6d4a85cca7d5c56d864c5a36d9283214d66fb7b5e7ca47b0b65b2078a6bb95f"
RECORD_NAME = "game-runtime-manifest.json"
LAUNCHER = "gamemd-spawn-ra2yrcpp.exe"
LOADER_LOGS = ("patch.stdout.txt", "patch.stderr.txt")
#: Inputs of the generated loader, recorded so an update can prove it is still current.
LAUNCHER_INPUTS = ("gamemd-spawn.exe", "_setup/patch_gamemd.py", "_setup/patches.txt", "addscn.exe")
SETUP_SOURCES = (("scripts/patch_gamemd.py", "patch_gamemd.py"), ("data/patches.txt", "patches.txt"))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def file_identity(info):
    """Fresh filesystem identity used only to invalidate this invocation's evidence."""
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


class FileDigests:
    """Reuse digests established by reading bytes in this invocation, never records."""

    def __init__(self):
        self._values = {}

    def invalidate(self, path):
        self._values.pop(os.path.abspath(path), None)

    def digest(self, path):
        path = Path(path)
        key = os.path.abspath(path)
        cached = self._values.get(key)
        if cached is not None and cached[0] == file_identity(path.stat()):
            return cached[1]
        self._values.pop(key, None)
        with path.open("rb") as stream:
            before = file_identity(os.fstat(stream.fileno()))
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = file_identity(os.fstat(stream.fileno()))
        if before != after or after != file_identity(path.stat()):
            raise ValueError(f"File changed while hashing: {path}")
        self._values[key] = (after, digest)
        return digest


#: Per-thread output prefix while several directories are prepared at once.
_REPORT = threading.local()


def _say(line):
    print(f"{getattr(_REPORT, 'prefix', '')}{line}", flush=True)


@contextmanager
def timed_stage(name):
    """Report real stage transitions and elapsed time, including failed stages.

    A parallel run prefixes every worker's lines except the first directory's,
    so the settings page tracks one coherent sequence instead of a blur.
    """
    started = time.perf_counter()
    state = "succeeded"
    _say(f"Progress: {name}=running")
    try:
        yield
    except BaseException:
        state = "failed"
        raise
    finally:
        _say(f"Timing: {name}={(time.perf_counter() - started) * 1000:.0f} ms")
        _say(f"Progress: {name}={state}")


def windows_path(path):
    return runtime_platform.windows_path(path)


def quote(value):
    return "'" + value.replace("'", "''") + "'"


def powershell(command, timeout=60):
    return runtime_platform.powershell(command, timeout=timeout, cwd=ROOT)


def validate_target(source, target, protected=(), *, existing=False):
    source = source.resolve(strict=True)
    resolved = target.resolve()
    if existing:
        if target.is_symlink() or not target.is_dir():
            raise ValueError("Update requires an existing regular target directory")
    elif target.exists() or target.is_symlink():
        raise ValueError("Target must be a new directory; existing files are preserved")
    for path in (source, *protected):
        path = path.resolve(strict=True)
        if resolved == path or resolved in path.parents or path in resolved.parents:
            raise ValueError(f"Target overlaps an input path: {path}")
    return source, resolved


def read_config(path):
    data = json.loads(path.read_text())
    required = {"source_dir", "spawner_archive", "map_file", "artifacts_dir", "windows_python"}
    optional = {"display", "spawn", "maps_dir", "port", "seat", "target_dir", "instances",
                "instances_root", "cpu_affinity"}
    if not isinstance(data, dict):
        raise ValueError("Config must be a JSON object")
    shapes = [key for key in ("target_dir", "instances", "instances_root") if key in data]
    if len(shapes) > 1:
        raise ValueError("Use only one of target_dir, instances and instances_root")
    if not shapes:
        required = required | {"target_dir"}
    if not required <= set(data) or set(data) - required - optional:
        raise ValueError(
            f"Config requires {', '.join(sorted(required))}; "
            "only display, spawn, maps_dir, port, seat, target_dir, instances, instances_root "
            "and cpu_affinity are optional")
    if "instances_root" in data:
        root = data["instances_root"]
        if not isinstance(root, str) or not root:
            raise ValueError("instances_root must be a path")
        if not runtime_platform.is_absolute_path(root):
            raise ValueError("Use an absolute path for instances_root")
    if any(not isinstance(data[key], str) or not data[key] for key in required):
        raise ValueError("All config values must be nonempty strings")
    for key in required - {"windows_python"}:
        if not runtime_platform.is_absolute_path(data[key]):
            raise ValueError(f"Use an absolute path for {key}")
    if "port" in data:
        port = data["port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("port must be an integer from 1 to 65535")
    if "seat" in data:
        seat = data["seat"]
        if isinstance(seat, bool) or not isinstance(seat, int) or not 0 <= seat < SPAWN_SLOTS:
            raise ValueError(f"seat must be an integer from 0 to {SPAWN_SLOTS - 1}")
    if "instances" in data:
        instances = data["instances"]
        if not isinstance(instances, list) or not instances:
            raise ValueError("instances must be a nonempty list")
        seen = set()
        for index, item in enumerate(instances):
            if not isinstance(item, dict):
                raise ValueError(f"instances[{index}] must be an object")
            unknown = set(item) - {"target_dir", "port"}
            if unknown:
                raise ValueError(f"instances[{index}] has unknown field(s): "
                                 + ", ".join(sorted(unknown)))
            directory = item.get("target_dir")
            if not isinstance(directory, str) or not directory:
                raise ValueError(f"instances[{index}].target_dir must be a path")
            if not runtime_platform.is_absolute_path(directory):
                raise ValueError(f"Use an absolute path for instances[{index}].target_dir")
            if Path(directory).resolve() in seen:
                raise ValueError(f"instances[{index}].target_dir is listed twice")
            seen.add(Path(directory).resolve())
            if "port" in item:
                port = item["port"]
                if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                    raise ValueError(f"instances[{index}].port must be an integer from 1 to 65535")
    if "maps_dir" in data:
        maps_dir = data["maps_dir"]
        if not isinstance(maps_dir, str):
            raise ValueError("maps_dir must be a string")
        if maps_dir and not runtime_platform.is_absolute_path(maps_dir):
            raise ValueError("Use an absolute path for maps_dir")
    game_display.settings(data)
    affinity.settings(data)
    return data


def write_exclusive(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def transfer(source, target, link=False):
    if target.exists() or target.is_symlink():
        raise ValueError(f"Refusing to overwrite: {target}")
    if link:
        hardlink(source, target)
    else:
        with source.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)


def hardlink(source, target):
    os.link(source, target)
    if not os.path.samefile(source, target):
        raise ValueError(f"Hardlink verification failed: {target}")


def replace_file(path, produce):
    """Replace `path` with whatever `produce` writes to a temporary sibling name."""
    temp = path.with_name(path.name + ".updating")
    if temp.exists() or temp.is_symlink():
        raise ValueError(f"Refusing an existing update temporary file: {temp}")
    try:
        produce(temp)
        os.replace(temp, path)
    finally:
        if temp.is_file() or temp.is_symlink():
            temp.unlink()


class TargetWriter:
    """Creates target files, or refreshes existing ones when updating."""

    def __init__(self, root, replace, *, digests=None):
        self.root = root
        self.replace = replace
        self.digests = digests if digests is not None else FileDigests()
        self.created = []
        self.replaced = []
        self.unchanged = []

    def _matches(self, path, predicate):
        if not path.is_file() or path.is_symlink():
            return False
        try:
            return bool(predicate(path))
        except OSError:
            return False

    def _settle(self, name, existed):
        (self.replaced if existed else self.created).append(name)

    def keep(self, name):
        self.unchanged.append(name)

    def bytes(self, name, data):
        """Write one byte string; returns the digest the target now holds."""
        path = self.root / name
        existed = path.is_file() and not path.is_symlink()
        digest = hashlib.sha256(data).hexdigest()
        if self.replace and existed and self._matches(path, lambda p: self.digests.digest(p) == digest):
            self.keep(name)
            return digest
        self.digests.invalidate(path)
        if self.replace:
            replace_file(path, lambda temp: temp.write_bytes(data))
        else:
            write_exclusive(path, data)
        self._settle(name, existed)
        return digest

    def copy(self, name, source, *, expected=None):
        """Copy checked bytes, refusing input changes before publishing replacements."""
        path = self.root / name
        existed = path.is_file() and not path.is_symlink()
        digest = self.digests.digest(source)
        if expected is not None and digest != expected:
            raise ValueError(f"Invalid or changed build artifact: {name}")
        if self.replace and existed and self._matches(path, lambda p: self.digests.digest(p) == digest):
            self.keep(name)
            return digest

        def produce(destination):
            actual = hashlib.sha256()
            with source.open("rb") as src, destination.open("xb") as dst:
                while block := src.read(1024 * 1024):
                    dst.write(block)
                    actual.update(block)
            if actual.hexdigest() != digest:
                raise ValueError(f"Source changed while copying: {source}")

        self.digests.invalidate(path)
        if self.replace:
            replace_file(path, produce)
        else:
            if path.exists() or path.is_symlink():
                raise ValueError(f"Refusing to overwrite: {path}")
            produce(path)
        self._settle(name, existed)
        return digest

    def link(self, name, source):
        path = self.root / name
        existed = path.is_file() and not path.is_symlink()

        def unchanged(candidate):
            return candidate.samefile(source) and candidate.stat().st_size == source.stat().st_size

        if self.replace and existed and self._matches(path, unchanged):
            return self.keep(name)
        self.digests.invalidate(path)
        if self.replace:
            replace_file(path, lambda temp: hardlink(source, temp))
        else:
            transfer(source, path, link=True)
        self._settle(name, existed)

    def generate(self, name, produce):
        """Write `name` with a producer that writes to whatever path it receives."""
        path = self.root / name
        existed = path.is_file() and not path.is_symlink()
        self.digests.invalidate(path)
        if self.replace:
            replace_file(path, produce)
        else:
            if existed or path.is_symlink():
                raise ValueError(f"Refusing to overwrite: {path}")
            produce(path)
        self._settle(name, existed)


def ensure_not_running(target):
    """Fail closed if the managed Windows launcher is running or cannot be checked."""
    if not runtime_platform.powershell_available():
        raise ValueError("Windows process inspection is required before preparing game files")
    running = game_process.instance_processes(target / LAUNCHER, require_paths=True)
    if running:
        raise ValueError(f"Game is running from {target}; close it before preparing or updating")


def discover_mixes(source):
    """Filter names before consulting Windows-mounted file metadata."""
    with os.scandir(source) as entries:
        return sorted(Path(entry.path) for entry in entries
                      if Path(entry.name).suffix.lower() == ".mix" and entry.is_file())


def load_context(config, *, existing=False):
    """Validate every input and return the resolved preparation context."""
    digests = FileDigests()
    display = game_display.settings(config)
    source = Path(config["source_dir"])
    archive = Path(config["spawner_archive"])
    map_file = Path(config["map_file"])
    artifacts = Path(config["artifacts_dir"])
    protected = (archive, map_file, artifacts, ROOT)
    if display.get("archive"):
        protected += (Path(display["archive"]),)
    for label, path in (("game source directory", source), ("artifacts directory", artifacts)):
        if not path.is_dir():
            raise ValueError(f"Missing {label}: {path}")
    for label, path in (("spawner archive", archive), ("map file", map_file)):
        if not path.is_file():
            raise ValueError(f"Missing {label}: {path}")
    source, target = validate_target(source, Path(config["target_dir"]), protected, existing=existing)
    display_dll = game_display.built_dll(artifacts) if display["backend"] == "cnc-ddraw" else None
    if digests.digest(archive) != SPAWNER_ARCHIVE_SHA256:
        raise ValueError("Spawner archive does not match the approved fingerprint")
    manifest = json.loads((artifacts / "manifest.json").read_text())
    with timed_stage("vendor"):
        source_info = vendor_sources.verify_vendor(UPSTREAM)
    if manifest["source_revision"] != source_info["source_revision"]:
        raise ValueError("Build manifest is not the pinned baseline")
    if manifest.get("source_fingerprint") != source_info["source_fingerprint"]:
        raise ValueError("Build artifacts do not match the current vendor sources")
    for name, info in manifest["files"].items():
        if Path(name).name != name or "\\" in name or digests.digest(artifacts / name) != info["sha256"]:
            raise ValueError(f"Invalid or changed build artifact: {name}")
    for name in ("libra2yrcpp.dll", "ra2yrcppcli.exe", "addscn.exe"):
        if name not in manifest["files"]:
            raise ValueError(f"Required artifact missing: {name}")
    map_data = map_file.read_bytes()
    if b"[Map]" not in map_data or b"[Basic]" not in map_data or b"\0" in map_data:
        raise ValueError("map_file must be an extracted plain INI map")
    game_inputs = ("gamemd.exe", "BINKW32.DLL", "Blowfish.dll", "RA2MD.INI")
    if display["backend"] == "source":
        game_inputs += ("ddraw.dll", "DDrawCompat.ini")
    for name in game_inputs:
        if not (source / name).is_file():
            raise ValueError(f"Missing game input: {name}")
    with timed_stage("scan_resources"):
        mixes = discover_mixes(source)
    if not mixes:
        raise ValueError("No game MIX resources found")
    return {"config": config, "source": source, "target": target, "archive": archive,
            "map_file": map_file, "artifacts": artifacts, "build": manifest,
            "source_info": source_info, "map_data": map_data, "mixes": mixes,
            "game_inputs": game_inputs, "display": display, "display_dll": display_dll,
            "digests": digests}


#: Every spawn.ini setting the runtime config may override, built from the one
#: schema the settings page and the host validator are generated from.
#: name -> (ini key, default, kind); kind is ("int", low, high), ("bool",) or
#: ("text", max length). Keys are spelled exactly as the spawner compares them.
def _field_kind(field):
    """Translate one schema field into the validator's kind tuple."""
    if field.kind == KIND_INT:
        return ("int", field.low, field.high)
    if field.kind == KIND_BOOL:
        return ("bool",)
    return ("text", field.max_length)


SPAWN_SETTINGS = {field.name: (field.key, field.default, _field_kind(field))
                  for field in SPAWN_FIELDS}


#: Values the spawner needs but this runtime keeps fixed.
SPAWN_HEADER = {
    "Scenario": "spawnmap.ini",
    "Side": "1",
    "FogOfWar": "No",
}
#: Keys the client writes on every launch from `[ForcedSpawnIniOptions]`.
#: They are not player choices here, so they are not part of `SPAWN_SETTINGS`.
SPAWN_FORCED = {
    "SidebarHack": "Yes",
    "ReconnectTimeout": "1400",
    "Protocol": "0",
    "FrameSendRate": "2",
    "AINamesByDifficulty": "Yes",
    "Observer.ShowAIOnSidebar": "Yes",
    "SpecialHouseIsAlly": "No",
    "DefeatedBecomesObserver": "Yes",
}
#: Render order, so the generated file stays diffable between runs.
SPAWN_ORDER = ("Name", "Scenario", "PlayerCount", "Side",
               *(field.key for field in SPAWN_FIELDS),
               *(key for key in SPAWN_HEADER if key not in ("Scenario", "Side")),
               *SPAWN_FORCED)


def spawn_settings(config):
    """Resolve and validate the optional `spawn` block of a runtime config."""
    raw = config.get("spawn", {})
    if not isinstance(raw, dict):
        raise ValueError("spawn must be an object")
    unknown = set(raw) - set(SPAWN_SETTINGS) - {PLAYERS_KEY}
    if unknown:
        raise ValueError(f"unknown spawn setting(s): {', '.join(sorted(unknown))}")
    settings = {}
    for name, (_, default, kind) in SPAWN_SETTINGS.items():
        value = raw.get(name, default)
        settings[name] = _check_spawn_value(name, value, kind)
    return settings


def _check_spawn_value(name, value, kind):
    """Reject a spawn value the spawner would misread, before it reaches the game."""
    if kind[0] == "int":
        low, high = kind[1], kind[2]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"spawn.{name} must be an integer")
        if not low <= value <= high:
            raise ValueError(f"spawn.{name} must be between {low} and {high}")
        return value
    if kind[0] == "bool":
        # The spawner accepts True/False, Yes/No, T/F and 1/0. Anything else,
        # including Off/On, silently falls back to the default.
        if not isinstance(value, bool):
            raise ValueError(f"spawn.{name} must be true or false")
        return "True" if value else "False"
    if kind[0] == "text":
        limit = kind[1]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"spawn.{name} must be a nonempty string")
        if len(value) > limit:
            raise ValueError(f"spawn.{name} must be at most {limit} characters")
        if any(character in "\r\n" for character in value):
            raise ValueError(f"spawn.{name} must be a single line")
        return value
    raise ValueError(f"spawn.{name} has no supported type")


#: Country index written for every AI slot. The spawner builds an AI player from
#: the house sections, so a slot without a country does not appear in the match.
AI_COUNTRY = 1


#: Slots a single-player match can describe, including the agent.
SPAWN_SLOTS = 8
#: Config key holding the explicit slot list.
PLAYERS_KEY = "players"
#: Kinds one slot can have; every agent slot is a human player of the match.
SLOT_AGENT, SLOT_COMPUTER, SLOT_EMPTY = "agent", "computer", "empty"
SLOT_KINDS = (SLOT_AGENT, SLOT_COMPUTER, SLOT_EMPTY)
#: Countries in the order the map lists its houses.
SPAWN_COUNTRIES = 10
#: Teams the lobby offers; 0 means the slot fights alone.
SPAWN_TEAMS = 4


def _slot(kind, *, country=AI_COUNTRY, color=0, team=0, start=0, difficulty=1,
          udp_port=None, name=None):
    return {"type": kind, "country": country, "color": color, "team": team,
            "start": start, "difficulty": difficulty, "udp_port": udp_port,
            "name": name}


def _check_slot(index, entry):
    """Validate one slot before it can reach the spawner."""
    if not isinstance(entry, dict):
        raise ValueError(f"spawn.players[{index}] must be an object")
    unknown = set(entry) - {"type", "country", "color", "team", "start",
                            "difficulty", "udp_port", "name"}
    if unknown:
        raise ValueError(f"spawn.players[{index}] has unknown field(s): "
                         + ", ".join(sorted(unknown)))
    slot = _slot(entry.get("type", SLOT_COMPUTER))
    if slot["type"] not in SLOT_KINDS:
        raise ValueError(f"spawn.players[{index}].type must be one of "
                         + ", ".join(SLOT_KINDS))
    for name, limit in (("country", SPAWN_COUNTRIES), ("color", SPAWN_COLORS),
                        ("difficulty", 3), ("start", 1 << 16),
                        ("team", SPAWN_TEAMS + 1)):
        value = entry.get(name, slot[name])
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < limit:
            raise ValueError(f"spawn.players[{index}].{name} must be an integer "
                             f"from 0 to {limit - 1}")
        slot[name] = value
    if "udp_port" in entry:
        port = entry["udp_port"]
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError(f"spawn.players[{index}].udp_port must be an integer "
                             "from 1 to 65535")
        slot["udp_port"] = port
    if "name" in entry:
        name = entry["name"]
        if isinstance(name, str) and ("\n" in name or "\r" in name):
            raise ValueError(f"spawn.players[{index}].name must be a single line")
        if not isinstance(name, str) or not name.strip() or len(name) > 39:
            raise ValueError(f"spawn.players[{index}].name must be a nonempty string "
                             "of at most 39 characters")
        slot["name"] = name
    return slot


def spawn_players(config):
    """The match slots in order: one or more agents, then the configured computers.

    Without an explicit ``players`` list the flat settings describe the same
    shape, so a configuration written before slot lists still renders.
    """
    raw = config.get("spawn", {})
    entries = raw.get(PLAYERS_KEY) if isinstance(raw, dict) else None
    if entries is None:
        settings = spawn_settings(config)
        slots = [_slot(SLOT_AGENT, country=AI_COUNTRY, color=settings["color"])]
        for index, color in enumerate(ai_colors(settings["color"], settings["ai_players"])):
            slots.append(_slot(SLOT_COMPUTER, color=color, start=index + 1,
                               difficulty=settings["ai_difficulty"]))
        return slots
    if not isinstance(entries, list) or not entries:
        raise ValueError("spawn.players must be a nonempty list")
    if len(entries) > SPAWN_SLOTS:
        raise ValueError(f"spawn.players may describe at most {SPAWN_SLOTS} slots")
    slots = [_check_slot(index, entry) for index, entry in enumerate(entries)]
    agents = [slot for slot in slots if slot["type"] == SLOT_AGENT]
    if not agents:
        raise ValueError("spawn.players must contain at least one agent slot")
    played = [slot for slot in slots if slot["type"] != SLOT_EMPTY]
    for name in ("color", "start"):
        values = [slot[name] for slot in played]
        if len(set(values)) != len(values):
            raise ValueError(f"spawn.players has duplicate {name} values")
    # Defaults count too: an explicit 1234 collides with the first seat's default.
    ports = [seat_port(slot, index) for index, slot in enumerate(agents)]
    if len(set(ports)) != len(ports):
        raise ValueError("spawn.players has duplicate udp_port values")
    return slots


def seat_agents(players):
    """Human seats in slot order; the seat index is a position in this list."""
    return [slot for slot in players if slot["type"] == SLOT_AGENT]


def seat_name(settings, agents, index):
    """One seat's in-game name: explicit, else the legacy field, else its seat number.

    A multi-seat match must not give every seat the same default name, and the
    name written into spawn.ini has to match the name recorded in instance.json.
    """
    explicit = agents[index].get("name")
    if explicit:
        return explicit
    return settings["name"] if len(agents) == 1 else f"Player{index + 1}"


def seat_port(seat, index):
    """UDP listen port for one agent seat; explicit values win."""
    return seat["udp_port"] if seat["udp_port"] is not None else DEFAULT_UDP_PORT + index


def spawn_config(config, map_bytes=b""):
    """Render this instance's spawn.ini from the fixed header, overrides and slots."""
    settings = spawn_settings(config)
    players = spawn_players(config)
    agents = seat_agents(players)
    seat = config.get("seat", 0)
    if seat >= len(agents):
        raise ValueError(f"seat {seat} is out of range; the match has "
                         f"{len(agents)} agent slot(s)")
    local = agents[seat]
    values = dict(SPAWN_HEADER)
    values.update(SPAWN_FORCED)
    for setting, (key, _, _) in SPAWN_SETTINGS.items():
        values[key] = str(settings[setting])
    # The slot list decides these, whatever the flat fields say.
    values["Name"] = seat_name(settings, agents, seat)
    values["PlayerCount"] = str(len(agents))
    values["Side"] = str(local["country"])
    values["Color"] = str(local["color"])
    values["Port"] = str(seat_port(local, seat))
    values["AIPlayers"] = str(sum(1 for slot in players if slot["type"] == SLOT_COMPUTER))
    lines = ["[Settings]"]
    seen = set()
    for key in (*SPAWN_ORDER, "Port"):
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"{key}={values[key]}")
    for index, slot in enumerate(agents):
        if index == seat:
            continue
        node = index + 1 if index < seat else index
        lines.extend((
            f"[Other{node}]",
            f"Name={seat_name(settings, agents, index)}",
            f"Side={slot['country']}",
            f"Color={slot['color']}",
            "IsSpectator=No",
            "Ip=127.0.0.1",
            f"Port={seat_port(slot, index)}",
        ))
    waypoints = starting_waypoints(map_bytes)
    if waypoints:
        # A slot the map cannot seat used to lose its [SpawnLocations] entry,
        # which silently let the game pick another position. The settings page
        # already flags that state, so preparation refuses it as well.
        for index, slot in enumerate(players):
            if slot["type"] != SLOT_EMPTY and slot["start"] not in waypoints:
                raise ValueError(
                    f"slot {index} starts at waypoint {slot['start']}, which this map "
                    f"does not define (available: {', '.join(map(str, waypoints))})")
    return "\n".join(lines) + "\n" + spawn_footer(players, waypoints)


#: Colour indexes the lobby offers; the client writes one per player.
SPAWN_COLORS = 8


def ai_colors(human_color, count):
    """Colour indexes for the AI slots, skipping the one the human took."""
    colors = [index for index in range(SPAWN_COLORS) if index != human_color][:count]
    while len(colors) < count:
        colors.append(colors[len(colors) % SPAWN_COLORS])
    return colors


def starting_waypoints(map_bytes):
    """Starting waypoint indexes the map declares, in spawn order.

    The header states how many starting points the map has; the `[Waypoints]`
    section carries their cells. A map can declare points it never defines, so
    only the intersection is used.
    """
    if not map_bytes:
        return []
    section = ""
    declared = 0
    defined = set()
    for raw in map_bytes.decode("latin-1", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key, value = key.strip(), value.strip()
        if key.lower() == "numberstartingpoints":
            try:
                declared = int(value)
            except ValueError:
                declared = 0
        elif section == "waypoints":
            try:
                defined.add(int(key))
            except ValueError:
                continue
    if declared <= 0:
        declared = max(defined) + 1 if defined else 0
    # A map cannot seat more slots than the match supports; capping the count
    # also keeps a map that declares an absurd number from looping over it.
    declared = min(declared, SPAWN_SLOTS)
    return [index for index in range(declared) if index in defined]


#: Alliance key suffixes, in the order the spawner numbers allies.
TEAM_WORDS = ("One", "Two", "Three", "Four", "Five", "Six", "Seven")


def slot_ids(players):
    """Multi slot id per position; empty slots take no id."""
    ids = {}
    next_id = 1
    for index, slot in enumerate(players):
        if slot["type"] == SLOT_EMPTY:
            continue
        ids[index] = next_id
        next_id += 1
    return ids


def alliance_sections(players, ids):
    """One section per team member listing every other member as an ally."""
    teams = {}
    for index, slot in enumerate(players):
        if slot["type"] == SLOT_EMPTY or slot["team"] <= 0:
            continue
        teams.setdefault(slot["team"], []).append(ids[index])
    lines = []
    for members in teams.values():
        if len(members) < 2:
            continue
        for house in members:
            lines.append(f"[Multi{house}_Alliances]")
            word = 0
            for ally in members:
                if ally == house:
                    continue
                lines.append(f"HouseAlly{TEAM_WORDS[word]}={ally - 1}")
                word += 1
    return lines


def spawn_footer(players, waypoints=()):
    """Describe every slot the spawner builds from house sections.

    Slot 1 is the agent, so computer *i* is `Multi{i + 2}`. The spawner reads the
    AI count, handicap, country and colour from these sections, and the starting
    locations cover the agent too, so neither side is left without a base.
    """
    ids = slot_ids(players)
    computers = [(ids[index], slot) for index, slot in enumerate(players)
                 if slot["type"] == SLOT_COMPUTER]
    lines = []
    if computers:
        lines.append("[HouseHandicaps]")
        lines.extend(f"Multi{slot_id}={slot['difficulty']}" for slot_id, slot in computers)
        lines.append("[HouseCountries]")
        lines.extend(f"Multi{slot_id}={slot['country']}" for slot_id, slot in computers)
        lines.append("[HouseColors]")
        lines.extend(f"Multi{slot_id}={slot['color']}" for slot_id, slot in computers)
    # A position the map does not define is left out: the game then picks one
    # itself instead of being handed an index with no cell behind it.
    available = set(waypoints)
    placed = [(ids[index], slot["start"]) for index, slot in enumerate(players)
              if slot["type"] != SLOT_EMPTY and slot["start"] in available]
    if placed:
        lines.append("[SpawnLocations]")
        lines.extend(f"Multi{slot_id}={start}" for slot_id, start in placed)
    lines.extend(alliance_sections(players, ids))
    return "\n".join(lines) + "\n" if lines else ""


#: Written next to the preparation record so a manager can describe this
#: instance without the run config that produced it.
INSTANCE_NAME = "instance.json"


def instance_configs(config):
    """One prepared-directory config per agent slot, sharing everything else."""
    if "instances" not in config and "instances_root" not in config:
        return [config]
    agents = seat_agents(spawn_players(config))
    seats = match_instances(config)
    if len(seats) != len(agents):
        raise ValueError(
            f"instances has {len(seats)} entries but the match has {len(agents)} agent slot(s)")
    configs = []
    for item in seats:
        derived = {key: value for key, value in config.items()
                   if key not in ("instances", "instances_root")}
        derived.update(target_dir=item["target_dir"], seat=item["seat"], port=item["port"])
        configs.append(derived)
    return configs


#: Spawn settings that describe seats or legacy single-player shape.
_MATCH_OPTION_EXCLUDE = frozenset({"name", "color", "ai_players", "ai_difficulty"})


def match_options(config):
    """The match-wide spawn options, with booleans returned as booleans."""
    settings = spawn_settings(config)
    options = {}
    for field in SPAWN_FIELDS:
        if field.name in _MATCH_OPTION_EXCLUDE:
            continue
        value = settings[field.name]
        if field.kind == KIND_BOOL:
            value = value == "True"
        if field.name == "game_speed":
            # The spawner's GameSpeed is inverted from the in-game speed selection.
            options["game_speed"] = game_speed_level(value)
            options["game_speed_raw"] = value
            continue
        options[field.name] = value
    return options


def _map_text(map_bytes):
    """Decode map INI text; official maps may use UTF-8, GBK or legacy bytes."""
    for encoding in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return map_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return map_bytes.decode("latin-1", errors="replace")


def _map_sections(map_bytes):
    """The map's text sections, preserving duplicate keys in file order."""
    sections = {}
    section = None
    for raw in _map_text(map_bytes).splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            continue
        if section is None or "=" not in line:
            continue
        key, _, value = line.partition("=")
        sections.setdefault(section, []).append((key.strip().lower(), value.strip()))
    return sections


def map_country_ids(map_bytes):
    """Country IDs for numeric spawn country slots, using `[Houses]` when present."""
    ids = [None] * len(COUNTRY_IDS)
    for key, value in _map_sections(map_bytes).get("houses", ()):
        try:
            index = int(key)
        except ValueError:
            continue
        if 0 <= index < len(ids) and value:
            ids[index] = value
    for index, fallback in enumerate(COUNTRY_IDS):
        if ids[index] is None:
            ids[index] = fallback
    return tuple(ids)


def map_summary(map_bytes):
    """Basic map facts available before entering the game."""
    sections = _map_sections(map_bytes) if map_bytes else {}
    basic = dict(sections.get("basic", ()))
    map_section = dict(sections.get("map", ()))

    def integer(value):
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if number >= 0 else None

    return {
        "name": basic.get("name") or None,
        "theater": map_section.get("theater") or None,
        "min_players": integer(basic.get("minplayer")),
        "max_players": integer(basic.get("maxplayer")),
        "starting_waypoints": starting_waypoints(map_bytes),
        "sha256": hashlib.sha256(map_bytes).hexdigest() if map_bytes else None,
    }


def match_players(config, country_ids=COUNTRY_IDS):
    """Every non-empty participant, including computer slots."""
    settings = spawn_settings(config)
    players = spawn_players(config)
    agents = seat_agents(players)
    ids = slot_ids(players)
    local_seat = config.get("seat", 0)
    rows = []
    agent_index = 0
    for slot_index, slot in enumerate(players):
        if slot["type"] == SLOT_EMPTY:
            continue
        if slot["type"] == SLOT_AGENT:
            index = agent_index
            agent_index += 1
            name = seat_name(settings, agents, index)
            kind = "human"
            seat_index = index
            is_local = index == local_seat
            difficulty = None
        else:
            name = None
            kind = "computer"
            seat_index = None
            is_local = False
            difficulty = slot["difficulty"]
        country = slot["country"]
        rows.append({
            "slot": slot_index,
            "multi_id": ids[slot_index],
            "seat_index": seat_index,
            "name": name,
            "type": kind,
            "is_local": is_local,
            "country": country,
            "country_id": country_ids[country] if country < len(country_ids) else None,
            "team": slot["team"],
            "color": slot["color"],
            "start_waypoint": slot["start"],
            "difficulty": difficulty,
            "house_id": None,
        })
    return rows


def match_info(config, map_bytes=b""):
    """Prepared, read-only match facts available before the game enters play."""
    return {
        "schema": 1,
        "source": "prepared",
        "local_seat": config.get("seat", 0),
        "options": match_options(config),
        "map": map_summary(map_bytes),
        "players": match_players(config, map_country_ids(map_bytes)),
    }


def instance_config(config, map_bytes=b""):
    """Describe the seat this directory plays, for match registration."""
    players = spawn_players(config)
    agents = seat_agents(players)
    seat = config.get("seat", 0)
    if seat >= len(agents):
        raise ValueError(f"seat {seat} is out of range; the match has "
                         f"{len(agents)} agent slot(s)")
    local = agents[seat]
    return {
        "schema": 1,
        "seat": seat,
        "name": seat_name(spawn_settings(config), agents, seat),
        "port": config.get("port", DEFAULT_SERVICE_PORT),
        "udp_port": seat_port(local, seat),
        "seats": [seat_name(spawn_settings(config), agents, index)
                  for index in range(len(agents))],
        "player_count": len(agents),
        "match_info": match_info(config, map_bytes),
    }


def probe_config(port=DEFAULT_SERVICE_PORT):
    return json.dumps({"port": port, "allowedHostsRegex": "127\\.0\\.0\\.1",
                       "logFilename": "ra2yrcpp.log"}, indent=2) + "\n"


def patch_loader(ctx, output):
    """Run the pinned patch tool, which also writes its own logs into `_setup`."""
    target, setup = ctx["target"], ctx["target"] / "_setup"
    args = [windows_path(setup / "patch_gamemd.py"), "--auto-patch", "--build-dir", windows_path(target),
            "--raw", windows_path(setup / "patches.txt"), "--input", windows_path(target / "gamemd-spawn.exe"),
            "--output", windows_path(output)]
    command = ("$ErrorActionPreference='Stop'; & " + quote(ctx["config"]["windows_python"]) + " "
               + " ".join(map(quote, args)) + "; exit $LASTEXITCODE")
    result = powershell(command)
    (setup / LOADER_LOGS[0]).write_text(result.stdout)
    (setup / LOADER_LOGS[1]).write_text(result.stderr)


#: WinMain creates a named mutex and exits when another instance already owns it.
#: Upstream skips the same call from a hook at this address; a jump to the
#: instruction after the mutex block is the static equivalent. Both values are
#: relative to the image base, because the launcher is rebased during patching.
MUTEX_JUMP_RVA = 0x2BBE56
MUTEX_SKIP_RVA = 0x2BBEE3
MUTEX_ORIGINAL = bytes.fromhex("68140f8400")


def _file_offset_for_va(blob, va):
    """Map a virtual address to a file offset using the PE section table."""
    if len(blob) < 0x40 or blob[:2] != b"MZ":
        raise ValueError("launcher is not a PE file")
    header = struct.unpack_from("<I", blob, 0x3C)[0]
    if blob[header:header + 4] != b"PE\0\0":
        raise ValueError("launcher has no PE signature")
    sections = struct.unpack_from("<H", blob, header + 6)[0]
    optional = struct.unpack_from("<H", blob, header + 20)[0]
    table = header + 24 + optional
    for index in range(sections):
        entry = table + index * 40
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from(
            "<IIII", blob, entry + 8)
        span = max(virtual_size, raw_size)
        if virtual_address <= va < virtual_address + span:
            return raw_pointer + (va - virtual_address)
    raise ValueError(f"address {va:#x} is outside every PE section")


def apply_mutex_skip(path):
    """Let a second game instance start by skipping the application mutex.

    The jump keeps the launcher's size, so every recorded hash still describes
    the file that runs; a changed instruction layout is refused rather than
    patched blindly.
    """
    blob = bytearray(path.read_bytes())
    offset = _file_offset_for_va(blob, MUTEX_JUMP_RVA)
    if bytes(blob[offset:offset + len(MUTEX_ORIGINAL)]) != MUTEX_ORIGINAL:
        raise ValueError("launcher does not contain the expected mutex check")
    displacement = MUTEX_SKIP_RVA - (MUTEX_JUMP_RVA + 5)
    blob[offset:offset + 5] = b"\xe9" + struct.pack("<i", displacement)
    path.write_bytes(blob)


def previous_entry(record, name):
    if record is not None:
        for entry in record.get("files", ()):
            if entry.get("file") == name:
                return entry
    return None


def loader_entry(ctx, writer, previous):
    """Patch the spawner into a launcher, unless the recorded inputs are all unchanged."""
    target, setup = ctx["target"], ctx["target"] / "_setup"
    output = target / LAUNCHER
    inputs = [{"file": name, "sha256": writer.digests.digest(target / name)} for name in LAUNCHER_INPUTS]
    recorded = previous_entry(previous, LAUNCHER)
    if (recorded is not None and recorded.get("inputs") == inputs
            and output.is_file() and not output.is_symlink() and writer.digests.digest(output) == recorded.get("sha256")
            and all((setup / name).is_file() for name in LOADER_LOGS)):
        writer.keep(LAUNCHER)
    else:
        for name in LOADER_LOGS:
            writer.digests.invalidate(setup / name)
        writer.generate(LAUNCHER, lambda temp: (patch_loader(ctx, temp),
                                                apply_mutex_skip(temp)))
    if not output.is_file() or output.stat().st_size <= (target / "gamemd-spawn.exe").stat().st_size:
        raise ValueError("Loader patch did not produce the expected new executable")
    return {"file": LAUNCHER, "role": "game-launcher", "method": "generated",
            "source": "pinned patch_gamemd.py + patches.txt + addscn + spawner",
            "patches": ["mutex-skip"], "inputs": inputs,
            "sha256": writer.digests.digest(output)}


def build_target(ctx, writer, previous=None, only=None):
    """Bring the target directory to the state described by the returned entries.

    ``only`` rebuilds a subset and carries every other entry over from
    ``previous`` unchanged, which is what a settings-only update needs: it skips
    verifying and hashing the whole directory.
    """
    source, target, artifacts = ctx["source"], ctx["target"], ctx["artifacts"]

    def wanted(name):
        return only is None or name in only

    entries = []
    # Immutable resource links share contents with the installation; only read them.
    for path in ctx["mixes"]:
        if not wanted(path.name):
            continue
        writer.link(path.name, path)
        entries.append({"file": path.name, "role": "game-resource", "method": "hardlink",
                        "source": str(path), "size_bytes": path.stat().st_size})
    for name in ctx["game_inputs"][1:]:
        if name in ("RA2MD.INI", "ddraw.dll", "DDrawCompat.ini") or not wanted(name):
            continue
        digest = writer.copy(name, source / name)
        entries.append({"file": name, "role": "game-runtime-input", "method": "copy",
                        "source": str(source / name), "sha256": digest})
    for name, data, metadata in ctx["display_plan"]:
        if not wanted(name):
            continue
        digest = writer.bytes(name, data)
        entries.append({**metadata, "file": name, "sha256": digest})
    spawner = [name for name in ("gamemd-spawn.exe", "cncnet5.dll") if wanted(name)]
    if spawner:
        with zipfile.ZipFile(ctx["archive"]) as zip_input:
            for name in spawner:
                digest = writer.bytes(name, zip_input.read("release/cncnet/" + name))
                entries.append({"file": name, "role": "spawner", "method": "archive-extract",
                                "source": str(ctx["archive"]), "member": "release/cncnet/" + name,
                                "sha256": digest})
    for name in ctx["build"]["files"]:
        if not wanted(name):
            continue
        digest = writer.copy(name, artifacts / name, expected=ctx["build"]["files"][name]["sha256"])
        entries.append({"file": name, "role": "engine-build", "method": "copy",
                        "source": str(artifacts / name), "sha256": digest})
    setup = target / "_setup"
    if only is None:
        setup.mkdir(exist_ok=True)
        for origin, name in SETUP_SOURCES:
            writer.copy("_setup/" + name, UPSTREAM / origin)
        entries.append(loader_entry(ctx, writer, previous))
        map_digest = writer.bytes("spawnmap.ini", ctx["map_data"])
        entries.append({"file": "spawnmap.ini", "role": "test-map", "method": "copy",
                        "source": str(ctx["map_file"]), "sha256": map_digest})
    generated = {}
    if wanted("spawn.ini"):
        generated["spawn.ini"] = writer.bytes(
            "spawn.ini", spawn_config(ctx["config"], ctx["map_data"]).replace("\n", "\r\n").encode())
    if wanted("ra2yrcpp.json"):
        generated["ra2yrcpp.json"] = writer.bytes(
            "ra2yrcpp.json", probe_config(ctx["config"].get("port", DEFAULT_SERVICE_PORT)).encode())
    if wanted(INSTANCE_NAME):
        generated[INSTANCE_NAME] = writer.bytes(
            INSTANCE_NAME, (json.dumps(instance_config(ctx["config"], ctx["map_data"]),
                                       indent=2) + "\n").encode())
    for name, digest in generated.items():
        entries.append({"file": name, "role": "runtime-config", "method": "generated",
                        "sha256": digest})
    if only is None:
        for name, role in (("patch_gamemd.py", "loader-source"), ("patches.txt", "loader-source"),
                           ("patch.stdout.txt", "loader-log"), ("patch.stderr.txt", "loader-log")):
            entries.append({"file": "_setup/" + name, "role": role,
                            "method": "copy" if role == "loader-source" else "generated",
                            "sha256": writer.digests.digest(setup / name)})
    if only is not None:
        built = {entry["file"] for entry in entries}
        carried = [entry for entry in (previous or {}).get("files", ())
                   if entry.get("file") not in built]
        entries = carried + entries
    return entries


#: Files a scoped update may rewrite. Everything else needs the full pass, because
#: its dependencies (map, display, launcher inputs) are not re-established here.
PARTIAL_FILES = frozenset({"spawn.ini", "ra2yrcpp.json", "instance.json"})

#: Provenance fields a scoped update cannot re-establish from the files it rewrites.
PROVENANCE_KEYS = ("source_dir", "source_revision", "source_fingerprint",
                   "project_revision", "project_dirty", "spawner_archive_sha256",
                   "display", "components")


def read_prepare_state(text):
    """Parse the opaque preparation state the settings page stores in the record.

    The page decides whether a run is still current and which part of the
    configuration moved; the script only carries its decision so the next run
    can read it from the directory it describes instead of a side file.
    """
    if text is None:
        return None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"--prepare-state is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError("--prepare-state must be a JSON object")
    if len(json.dumps(data, ensure_ascii=False).encode()) > 4096:
        raise ValueError("--prepare-state is too large")
    return data


def write_record(target, ctx, entries, *, replace, previous=None, prepare_state=None):
    record = {"source_dir": str(ctx["source"]), "target_dir": str(target), **ctx["source_info"],
              "spawner_archive_sha256": SPAWNER_ARCHIVE_SHA256, "display": ctx["display_state"], "files": entries,
              "linked_bytes": sum(entry["size_bytes"] for entry in entries if entry["method"] == "hardlink")}
    if prepare_state is not None:
        record["prepare_state"] = prepare_state
    if previous is not None:
        for key in PROVENANCE_KEYS:
            if key in previous:
                record[key] = previous[key]
    data = (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode()
    if replace:
        replace_file(target / RECORD_NAME, lambda temp: temp.write_bytes(data))
    else:
        write_exclusive(target / RECORD_NAME, data)
    return record


def read_record(target):
    path = target / RECORD_NAME
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing {RECORD_NAME}; prepare a new directory instead of updating")
    record = json.loads(path.read_text())
    if not isinstance(record, dict) or not isinstance(record.get("files"), list):
        raise ValueError(f"Invalid {RECORD_NAME}")
    for entry in record["files"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ValueError(f"Invalid entry in {RECORD_NAME}")
    return record


#: Roles this script writes itself; `--repair-generated` may rebuild them.
GENERATED_METHODS = frozenset({"generated"})


def verify_existing(target, record, *, repair_generated=False, digests=None):
    """Refuse to update over files that changed after they were prepared.

    Missing files are rebuilt by the update; unrecognized extras are only reported,
    because the game writes its own logs and crash reports into this directory.

    `repair_generated` treats this script's own output as missing so it is written
    again. Files taken from the user's installation, hardlinks and the managed
    display settings stay protected: that flag is not a way around them.
    """
    digests = digests if digests is not None else FileDigests()
    missing, extras = [], []
    known = {entry["file"] for entry in record["files"]} | {RECORD_NAME}
    if repair_generated:
        record = {"files": [entry for entry in record["files"]
                            if entry.get("method") not in GENERATED_METHODS]}
    for entry in record["files"]:
        path = target / entry["file"]
        if not path.is_file() or path.is_symlink():
            missing.append(entry["file"])
            continue
        if entry.get("method") == "hardlink":
            try:
                intact = Path(entry.get("source", "")).is_file() and path.samefile(entry["source"])
            except OSError:
                intact = False
            if not intact:
                raise ValueError(f"No longer the prepared hardlink: {entry['file']}")
        elif entry.get("method") == "managed-ini":
            if entry["file"] != "RA2MD.INI":
                raise ValueError("Only RA2MD.INI may contain managed display fields")
            game_display.verify_managed_ini(path.read_bytes(), entry)
        elif entry.get("method") == "game-config":
            # The game rewrites its own settings here, so its content is not an
            # indication that the preparation was tampered with.
            continue
        elif digests.digest(path) != entry.get("sha256"):
            raise ValueError(f"Modified since preparation: {entry['file']}")
    for directory, _, names in os.walk(target, followlinks=False):
        for name in names:
            path = Path(directory) / name
            relative = path.relative_to(target).as_posix()
            if path.is_symlink() or relative not in known:
                extras.append(relative)
    return missing, extras


def scoped_update_blockers(ctx, record, only):
    """Files a scoped update would leave describing a different configuration.

    ``--only`` rewrites the files it names and carries every other record entry
    over untouched, so the map, the display deployment and the generated files
    it did not select stay as they were. That is only safe while the
    configuration still renders exactly what the record says; otherwise the
    directory would mix two configurations and the caller needs a full update.
    """
    blockers = []
    map_entry = previous_entry(record, "spawnmap.ini")
    if map_entry is None or map_entry.get("sha256") != hashlib.sha256(ctx["map_data"]).hexdigest():
        blockers.append("map_file")
    rendered = {
        "spawn.ini": spawn_config(ctx["config"], ctx["map_data"]).replace("\n", "\r\n").encode(),
        "instance.json": (json.dumps(instance_config(ctx["config"], ctx["map_data"]),
                                    indent=2) + "\n").encode(),
        "ra2yrcpp.json": probe_config(ctx["config"].get("port", DEFAULT_SERVICE_PORT)).encode(),
    }
    for name, data in rendered.items():
        if name in only:
            continue
        entry = previous_entry(record, name)
        if entry is None or entry.get("sha256") != hashlib.sha256(data).hexdigest():
            blockers.append(name)
    if ctx["display_state"] != record.get("display"):
        blockers.append("display")
    return sorted(set(blockers))


def prepare(config, *, prepare_state=None):
    with timed_stage("inputs"):
        ctx = load_context(config)
    target = ctx["target"]
    with timed_stage("process_check"):
        ensure_not_running(target)
    with timed_stage("display"):
        ctx["display_plan"], ctx["display_state"] = game_display.plan(ctx)
    target.mkdir(parents=True)
    try:
        with timed_stage("deploy"):
            entries = build_target(ctx, TargetWriter(target, replace=False, digests=ctx["digests"]))
        with timed_stage("record"):
            record = write_record(target, ctx, entries, replace=False,
                                  prepare_state=prepare_state)
    except BaseException:
        print(f"Preparation failed; partial directory preserved for inspection: {target}", file=sys.stderr)
        raise
    print(f"Prepared: {target}")
    print(f"Hardlinked resources: {record['linked_bytes'] / 1024**3:.2f} GiB")


def update(config, *, repair_generated=False, only=None, prepare_state=None):
    with timed_stage("inputs"):
        ctx = load_context(config, existing=True)
    target = ctx["target"]
    record = read_record(target)
    if only is not None and only & {"instance.json", "ra2yrcpp.json"}:
        # Both files carry the service port; rewriting one alone leaves the
        # process probe and the tool connection pointing at different ports.
        only = set(only) | {"instance.json", "ra2yrcpp.json"}
    if only is not None:
        produced = {entry["file"] for entry in record["files"]}
        unknown = sorted(set(only) - produced)
        if unknown:
            raise ValueError("--only names files this preparation did not produce: "
                             + ", ".join(unknown))
        blocked = sorted(set(only) - PARTIAL_FILES)
        if blocked:
            raise ValueError("--only supports " + ", ".join(sorted(PARTIAL_FILES))
                             + "; use a full --update to rewrite: " + ", ".join(blocked))
    with timed_stage("verify"):
        missing, extras = (([], []) if only is not None else verify_existing(
            target, record, repair_generated=repair_generated, digests=ctx["digests"]))
    with timed_stage("display"):
        ctx["display_plan"], ctx["display_state"] = game_display.plan(ctx, record)
    if only is not None:
        blockers = scoped_update_blockers(ctx, record, only)
        if blockers:
            raise ValueError("--only would leave files the configuration changed: "
                             + ", ".join(blockers) + "; run a full --update")
    with timed_stage("process_check"):
        ensure_not_running(target)
    writer = TargetWriter(target, replace=True, digests=ctx["digests"])
    try:
        with timed_stage("deploy"):
            entries = build_target(ctx, writer, record, only=only)
        with timed_stage("record"):
            write_record(target, ctx, entries, replace=True,
                         previous=record if only is not None else None,
                         prepare_state=prepare_state)
    except BaseException:
        print(f"Update failed; partial changes are preserved for inspection: {target}", file=sys.stderr)
        raise
    print(f"Updated: {target}")
    print(f"Replaced: {', '.join(writer.replaced) if writer.replaced else 'nothing'}")
    print(f"Created: {', '.join(writer.created) if writer.created else 'nothing'}")
    print(f"Unchanged: {len(writer.unchanged)} files")
    if missing:
        print(f"Was missing: {', '.join(sorted(missing))}")
    if extras:
        print(f"Left in place (not part of the preparation): {', '.join(sorted(extras))}")


def unused_pool_directories(root, configs):
    """Seat directories under a pool root that this match does not use."""
    used = {Path(config["target_dir"]).name for config in configs}
    try:
        names = [path.name for path in Path(root).iterdir() if path.is_dir()]
    except OSError:
        return []
    return sorted(name for name in names
                  if re.fullmatch(r"inst-\d+", name) and name not in used)


def run_instances(configs, *, update_mode, repair_generated=False, only=None,
                  prepare_state=None, jobs=None):
    """Prepare or update every seat directory, one task per directory.

    The directories share only read-only inputs: temporary files, records and
    the launcher patch all stay inside one target, so the tasks do not race.
    """
    if jobs is None or jobs < 1:
        jobs = len(configs)
    jobs = max(1, min(jobs, len(configs), SPAWN_SLOTS))

    def one(index_and_config):
        index, config = index_and_config
        _REPORT.prefix = "" if index == 0 else f"[inst-{index + 1}] "
        try:
            # A pool mixes prepared and missing directories: update the ones
            # with a record, create the ones that do not exist yet, and refuse
            # to touch an existing directory that was never prepared.
            if update_mode:
                target = Path(config["target_dir"])
                if (target / RECORD_NAME).is_file():
                    update(config, repair_generated=repair_generated, only=only,
                           prepare_state=prepare_state)
                elif target.exists():
                    raise ValueError(f"{target} 已存在但不是已准备的游戏目录；"
                                     "先改名或清空，或把它从目录池中排除")
                else:
                    prepare(config, prepare_state=prepare_state)
            else:
                prepare(config, prepare_state=prepare_state)
            return None
        except BaseException as error:  # noqa: BLE001 - reported after the others finish
            return error
        finally:
            _REPORT.prefix = ""

    if jobs == 1:
        outcomes = [one(item) for item in enumerate(configs)]
    else:
        print(f"Preparing {len(configs)} directories with {jobs} workers", flush=True)
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            outcomes = list(pool.map(one, list(enumerate(configs))))
    failures = [(config.get("target_dir"), outcome) for config, outcome in zip(configs, outcomes)
                if isinstance(outcome, BaseException)]
    for directory, error in failures:
        print(f"Failed: {directory}: {error}", file=sys.stderr)
    if failures:
        raise failures[0][1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--update", action="store_true",
                        help="Refresh an existing prepared directory instead of creating a new one")
    parser.add_argument("--repair-generated", action="store_true",
                        help="With --update, rewrite the files this script generates even if "
                             "they were edited outside it; user files stay protected")
    parser.add_argument("--only", metavar="FILE[,FILE]",
                        help="With --update, rewrite only spawn.ini, ra2yrcpp.json and/or instance.json and "
                             "carry the rest of the record over untouched; the full "
                             "verification is skipped")
    parser.add_argument("--prepare-state", metavar="JSON", default=None,
                        help="Opaque state from the settings page, stored in each record so "
                             "a later run can tell what the directory was prepared from")
    parser.add_argument("--jobs", type=int, default=None, metavar="N",
                        help="Directories to prepare at once (default: one per directory)")
    args = parser.parse_args()
    try:
        if args.repair_generated and not args.update:
            parser.error("--repair-generated only applies with --update")
        only = None
        if args.only is not None:
            if not args.update:
                parser.error("--only only applies with --update")
            only = {name.strip() for name in args.only.split(",") if name.strip()}
            if not only:
                parser.error("--only needs at least one file name")
        prepare_state = read_prepare_state(args.prepare_state)
        with timed_stage("total"):
            config = read_config(args.config if args.config is not None else default_config_path())
            # Every seat directory is prepared from the same configuration,
            # differing only in identity; they are independent, so prepare them
            # side by side.
            configs = instance_configs(config)
            run_instances(configs, update_mode=args.update,
                          repair_generated=args.repair_generated, only=only,
                          prepare_state=prepare_state, jobs=args.jobs)
            root = config.get("instances_root")
            if isinstance(root, str) and root:
                # Report, never touch: a directory outside this match is not ours to manage.
                extra = unused_pool_directories(root, configs)
                if extra:
                    print("未参与本局的目录（未改动）：" + ", ".join(extra))
    except (ValueError, KeyError, OSError, RuntimeError,
            subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print(f"{'Update' if args.update else 'Preparation'} failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
