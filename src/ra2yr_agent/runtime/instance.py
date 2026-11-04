"""Game instance identity and prepared-directory validation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from ra2yr_agent.runtime.process import EXE
from ra2yr_agent.runtime import affinity
from ra2yr_agent.paths import config_path
from ra2yr_agent.spawn_schema import SERVICE_PORT_BASE, UDP_PORT_BASE

CONFIG_ENV = "RA2YR_GAME_CONFIG"
MANIFEST_NAME = "game-runtime-manifest.json"
#: Written by the preparation step next to the preparation record.
INSTANCE_NAME = "instance.json"
#: The only instance description this runtime understands.
INSTANCE_SCHEMA = 1


class GameProcessState(IntEnum):
    """Whether a prepared launcher process currently exists."""

    STOPPED = 0
    RUNNING = 1

    def __str__(self) -> str:
        return self.name.lower()


class GameProcessError(RuntimeError):
    """A game instance could not be located, started or stopped safely."""


@dataclass(frozen=True)
class GameInstance:
    """One prepared game process, identified independently of its PID."""

    game_id: str
    pid: int
    created_at: str
    executable: str
    directory: str
    port: int
    engine_ready: bool
    state: GameProcessState

    def to_dict(self) -> dict:
        return {
            "game_id": self.game_id,
            "pid": self.pid,
            "state": str(self.state),
            "engine_ready": self.engine_ready,
            "port": self.port,
            "directory": self.directory,
        }


def default_config_path() -> Path:
    override = os.environ.get(CONFIG_ENV)
    if override:
        return Path(override).expanduser().resolve()
    return config_path("game-runtime.local.json")


def load_config(path) -> dict:
    path = Path(path)
    try:
        data = json.loads(path.read_text())
    except OSError as error:
        raise GameProcessError(f"cannot read game config {path}: {error}") from error
    except (UnicodeError, json.JSONDecodeError) as error:
        raise GameProcessError(f"invalid game config {path}: {error}") from error
    if not isinstance(data, dict):
        raise GameProcessError(f"game config must be a JSON object: {path}")
    target = data.get("target_dir")
    if not isinstance(target, str) or not target:
        if "instances_root" in data or "instances" in data:
            raise GameProcessError(
                f"game config describes a directory pool, not a single directory: {path}; "
                "use the match tools (get_current_match/start_match) or name one target_dir")
        raise GameProcessError(f"game config has no target_dir: {path}")
    if not Path(target).is_absolute():
        raise GameProcessError(f"target_dir must be an absolute path: {target}")
    try:
        affinity.settings(data)
    except ValueError as error:
        raise GameProcessError(f"invalid game config {path}: {error}") from error
    return data


#: RA2YRCPP service port of the first seat when the config does not name one.
DEFAULT_SERVICE_PORT = SERVICE_PORT_BASE
#: First UDP port a human seat listens on when the slot does not name one.
DEFAULT_UDP_PORT = UDP_PORT_BASE


def match_instances(config) -> list[dict]:
    """Identity of every seat directory a match configuration describes.

    A configuration either names one ``target_dir`` (a standalone instance) or an
    ``instances`` list with one entry per agent slot. The list is the shared
    match description; only these identity fields differ between directories,
    so ports default to the base port plus the seat index.
    """
    root = config.get("instances_root")
    if isinstance(root, str) and root:
        # A pool: seat i always lives in the same directory, so changing the
        # player count only touches the directories the match actually needs.
        base = service_port_of(config)
        count = agent_count(config)
        if count < 1:
            raise GameProcessError("spawn.players 至少要有一个 agent 槽位，目录池才有所指")
        seats = [{"target_dir": str(Path(root) / f"inst-{index + 1}"), "port": base + index,
                  "seat": index} for index in range(count)]
        _check_unique_ports(seats)
        return seats
    instances = config.get("instances")
    if instances is None:
        target = config.get("target_dir")
        if not isinstance(target, str) or not target:
            raise GameProcessError("game config has no target_dir, instances or instances_root")
        # A standalone directory still declares which agent slot it plays.
        seat = config.get("seat", 0)
        if isinstance(seat, bool) or not isinstance(seat, int) or not 0 <= seat < 8:
            raise GameProcessError("seat must be an integer from 0 to 7")
        return [{"target_dir": target, "port": service_port_of(config), "seat": seat}]
    if not isinstance(instances, list) or not instances:
        raise GameProcessError("instances must be a nonempty list")
    base = service_port_of(config)
    seats = []
    for index, item in enumerate(instances):
        if not isinstance(item, dict) or not isinstance(item.get("target_dir"), str):
            raise GameProcessError(f"instances[{index}] has no target_dir")
        port = item.get("port", base + index)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise GameProcessError(f"instances[{index}].port must be an integer from 1 to 65535")
        seats.append({"target_dir": item["target_dir"], "port": port, "seat": index})
    _check_unique_ports(seats)
    return seats


def _check_unique_ports(seats) -> None:
    """Every seat needs its own service port; a collision fails at bind time."""
    seen = set()
    for seat in seats:
        port = seat["port"]
        if not 1 <= port <= 65535:
            raise GameProcessError(
                f"seat {seat['seat']} would use service port {port}, outside 1-65535; "
                "lower the base port or set the instance port explicitly")
        if port in seen:
            raise GameProcessError(f"two seats would use service port {port}")
        seen.add(port)


def agent_count(config) -> int:
    """Human seats the configuration describes; one when the slot list is implicit."""
    spawn = config.get("spawn")
    players = spawn.get("players") if isinstance(spawn, dict) else None
    if not isinstance(players, list):
        return 1
    # The preparation step defaults a slot type to computer, so count the same way.
    agents = sum(1 for entry in players if isinstance(entry, dict)
                 and entry.get("type", "computer") == "agent")
    if agents > 8:
        raise GameProcessError("spawn.players may describe at most 8 slots")
    return agents


def seat_names(config) -> list[str]:
    """In-game name of every agent seat, with the preparation's defaults.

    An unnamed slot is named after its seat (the flat ``spawn.name`` only for a
    single-seat match), which is exactly what the preparation writes.
    """
    spawn = config.get("spawn")
    spawn = spawn if isinstance(spawn, dict) else {}
    flat = spawn.get("name")
    flat = flat if isinstance(flat, str) and flat else "Agent"
    players = spawn.get("players")
    if not isinstance(players, list):
        return [flat]
    agents = [entry for entry in players
              if isinstance(entry, dict) and entry.get("type", "computer") == "agent"]
    names = []
    for index, entry in enumerate(agents):
        name = entry.get("name")
        if isinstance(name, str) and name:
            names.append(name)
        else:
            names.append(flat if len(agents) == 1 else f"Player{index + 1}")
    return names


def agent_udp_ports(config) -> list[int]:
    """UDP listen port of each agent seat: explicit, else 1234 + seat index."""
    spawn = config.get("spawn")
    players = spawn.get("players") if isinstance(spawn, dict) else None
    if not isinstance(players, list):
        return [DEFAULT_UDP_PORT]
    ports = []
    for entry in players:
        if not isinstance(entry, dict) or entry.get("type", "computer") != "agent":
            continue
        port = entry.get("udp_port")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            port = DEFAULT_UDP_PORT + len(ports)
        ports.append(port)
    return ports


def service_port_of(config) -> int:
    port = config.get("port", DEFAULT_SERVICE_PORT)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise GameProcessError("port must be an integer from 1 to 65535")
    return port


def target_directory(config) -> tuple[Path, Path]:
    """The prepared directory and launcher, after checking the preparation marker.

    File hashes are verified by ``prepare_game.py --update``; this only refuses a
    directory that the preparation step clearly did not produce.
    """
    target = Path(config["target_dir"])
    if not target.is_dir():
        raise GameProcessError(f"Prepared game directory is missing: {target}")
    manifest = target / MANIFEST_NAME
    if not manifest.is_file():
        raise GameProcessError(f"Not a prepared game directory: {manifest} is missing")
    try:
        record = json.loads(manifest.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise GameProcessError(f"Unreadable preparation record {manifest}: {error}") from error
    if not isinstance(record, dict) or not isinstance(record.get("files"), list):
        raise GameProcessError(f"Invalid preparation record: {manifest}")
    executable = target / EXE
    if not executable.is_file():
        raise GameProcessError(f"Missing game launcher: {executable}")
    return target, executable


def read_instance(target) -> dict:
    """Read and validate one prepared directory's self-description.

    The file names the seat this directory plays, which is what decides its CPU
    core; a directory without one is still a valid game directory, so callers
    that only need the launcher do not read this.
    """
    target = Path(target)
    path = target / INSTANCE_NAME
    if not path.is_file():
        raise GameProcessError(f"not a registered instance: {path} is missing")
    if not (target / MANIFEST_NAME).is_file():
        raise GameProcessError(f"not a prepared game directory: {target}")
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise GameProcessError(f"unreadable instance description {path}: {error}") from error
    if not isinstance(data, dict) or data.get("schema") != INSTANCE_SCHEMA:
        raise GameProcessError(f"unsupported instance description: {path}")
    seat, port = data.get("seat"), data.get("port")
    if isinstance(seat, bool) or not isinstance(seat, int) or seat < 0:
        raise GameProcessError(f"instance description has no seat: {path}")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise GameProcessError(f"instance description has no service port: {path}")
    name = data.get("name")
    udp = data.get("udp_port")
    count = data.get("player_count")
    return {"seat": seat, "port": port,
            "name": name if isinstance(name, str) and name else f"Player{seat + 1}",
            "udp_port": udp if isinstance(udp, int) and not isinstance(udp, bool) else None,
            "player_count": count if isinstance(count, int) and not isinstance(count, bool) else None,
            "seats": data.get("seats") if isinstance(data.get("seats"), list) else []}


#: spawn.ini settings `get_current_match` reports as the prepared declaration.
SPAWN_DECLARATION_KEYS = ("PlayerCount", "Side", "Color", "Credits", "GameSpeed",
                          "TechLevel", "ShortGame", "FogOfWar")


def _read_ini_sections(path: Path) -> dict[str, dict[str, str]]:
    """Read the flat ``key=value`` sections of a generated spawn.ini."""
    sections: dict[str, dict[str, str]] = {}
    section: dict[str, str] | None = None
    for raw in path.read_text(encoding="latin-1").splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = sections.setdefault(line[1:-1].strip(), {})
            continue
        if section is None or "=" not in line:
            continue
        key, _, value = line.partition("=")
        section[key.strip()] = value.strip()
    return sections


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_bool(value):
    if value is None:
        return None
    return str(value).strip().lower() in ("true", "yes", "1")


def spawn_declaration(directory, seat: int, players=None) -> dict | None:
    """The spawn.ini values this seat was prepared with, not live state.

    ``players`` is the configuration's slot list; it is what maps a seat index
    (counted over agent slots) to its ``Multi`` slot in ``[SpawnLocations]``.
    """
    path = Path(directory) / "spawn.ini"
    try:
        sections = _read_ini_sections(path)
    except (OSError, UnicodeError):
        return None
    settings = sections.get("Settings", {})
    locations = sections.get("SpawnLocations", {})
    local_slot = None
    if isinstance(players, list):
        position = None
        agents = 0
        for index, slot in enumerate(players):
            if not isinstance(slot, dict) or slot.get("type", "computer") != "agent":
                continue
            if agents == seat:
                position = index
                break
            agents += 1
        if position is not None:
            local_slot = sum(1 for slot in players[:position + 1]
                             if isinstance(slot, dict) and slot.get("type") != "empty")
    start = _as_int(locations.get(f"Multi{local_slot}")) if local_slot is not None else None
    declaration = {
        "source": "spawn.ini",
        "player_count": _as_int(settings.get("PlayerCount")),
        "side": _as_int(settings.get("Side")),
        "color": _as_int(settings.get("Color")),
        "credits": _as_int(settings.get("Credits")),
        "game_speed": _as_int(settings.get("GameSpeed")),
        "tech_level": _as_int(settings.get("TechLevel")),
        "short_game": _as_bool(settings.get("ShortGame")),
        "fog_of_war": _as_bool(settings.get("FogOfWar")),
        "start_waypoint": start,
    }
    return declaration
