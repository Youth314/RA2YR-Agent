"""Matches: several prepared instances driven by one server.

A match is a group of seats, each backed by its own prepared directory. The
registry owns the connections, so a game restart re-attaches instead of losing
the registration: seats keep their identity while the port behind them is
probed again.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ra2yr_agent.runtime import GameProcessManager, GameProcessError
from ra2yr_agent.runtime.instance import MANIFEST_NAME

#: Written by the preparation step next to the preparation record.
INSTANCE_NAME = "instance.json"
#: The only instance description this module understands.
INSTANCE_SCHEMA = 1


class MatchError(ValueError):
    """A match or seat could not be registered or resolved."""


@dataclass
class Seat:
    """One player slot of a match, backed by one prepared directory."""

    name: str
    index: int
    target: Path
    port: int
    manager: GameProcessManager
    engine: object | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        return {"seat": self.index, "name": self.name,
                "directory": str(self.target), "port": self.port}


@dataclass
class Match:
    """A group of seats that play together."""

    id: str
    seats: list[Seat]
    name: str = ""

    def to_dict(self) -> dict:
        return {"match": self.id, "name": self.name,
                "seats": [seat.to_dict() for seat in self.seats]}


def read_instance(target) -> dict:
    """Read one prepared directory's self-description."""
    target = Path(target)
    path = target / INSTANCE_NAME
    if not path.is_file():
        raise MatchError(f"not a registered instance: {path} is missing")
    if not (target / MANIFEST_NAME).is_file():
        raise MatchError(f"not a prepared game directory: {target}")
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise MatchError(f"unreadable instance description {path}: {error}") from error
    if not isinstance(data, dict) or data.get("schema") != INSTANCE_SCHEMA:
        raise MatchError(f"unsupported instance description: {path}")
    seat, port = data.get("seat"), data.get("port")
    if isinstance(seat, bool) or not isinstance(seat, int) or seat < 0:
        raise MatchError(f"instance description has no seat: {path}")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise MatchError(f"instance description has no service port: {path}")
    name = data.get("name")
    return {"seat": seat, "port": port,
            "name": name if isinstance(name, str) and name else f"Player{seat + 1}",
            "seats": data.get("seats") if isinstance(data.get("seats"), list) else []}


class MatchRegistry:
    """Every match this server knows, and the connection behind each seat."""

    def __init__(self, *, manager_factory=None, engine_factory=None) -> None:
        self._matches: dict[str, Match] = {}
        self._manager = manager_factory or (lambda target: GameProcessManager(target=target))
        self._engine_factory = engine_factory or self._default_engine

    @staticmethod
    def _default_engine(seat: Seat):
        from ra2yr_agent.engine_port import EnginePort

        return EnginePort(port=seat.port)

    # -- registration ------------------------------------------------------

    def create(self, targets, name="") -> Match:
        """Register the seats described by these prepared directories."""
        if not targets:
            raise MatchError("a match needs at least one prepared directory")
        seats = []
        seen_ports = set()
        for target in targets:
            info = read_instance(target)
            if info["port"] in seen_ports:
                raise MatchError(f"two seats share service port {info['port']}")
            seen_ports.add(info["port"])
            seats.append(Seat(name=info["name"], index=info["seat"],
                              target=Path(target), port=info["port"],
                              manager=self._manager(Path(target))))
        seats.sort(key=lambda seat: seat.index)
        if len({seat.index for seat in seats}) != len(seats):
            raise MatchError("two directories claim the same seat")
        match = Match(id="match-" + uuid.uuid4().hex, seats=seats, name=name)
        self._matches[match.id] = match
        return match

    def get(self, match_id) -> Match:
        match = self._matches.get(match_id)
        if match is None:
            raise MatchError(f"unknown match {match_id}")
        return match

    def seats(self, match_id=None) -> list[Seat]:
        if match_id is not None:
            return self.get(match_id).seats
        return [seat for match in self._matches.values() for seat in match.seats]

    def matches(self) -> list[Match]:
        return list(self._matches.values())

    # -- connections -------------------------------------------------------

    def engine(self, seat: Seat):
        """The connection for one seat, created once and re-attached on restart."""
        if seat.engine is None:
            seat.engine = self._engine_factory(seat)
        return seat.engine

    def attach(self, seat: Seat) -> dict:
        """Attach the command channel to whatever the directory is running now."""
        engine = self.engine(seat)
        return engine.attach_game()

    def status(self, match_id=None) -> dict:
        matches = [self.get(match_id)] if match_id is not None else self.matches()
        report = []
        for match in matches:
            seats = []
            for seat in match.seats:
                try:
                    seats.append({**seat.to_dict(), **seat.manager.status()})
                except (GameProcessError, OSError) as error:
                    seats.append({**seat.to_dict(), "state": "error", "message": str(error)})
            report.append({"match": match.id, "name": match.name, "seats": seats})
        return {"matches": report}

    def close(self) -> None:
        for seat in self.seats():
            engine, seat.engine = seat.engine, None
            close = getattr(engine, "close", None)
            if callable(close):
                close()
        self._matches.clear()
