"""Matches: several prepared instances driven by one server.

A match is a group of seats, each backed by its own prepared directory. The
registry owns the connections, so a game restart re-attaches instead of losing
the registration: seats keep their identity while the port behind them is
probed again.
"""

from __future__ import annotations

import hashlib
import secrets
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ra2yr_agent.runtime import GameProcessManager, GameProcessError
from ra2yr_agent.seat_lease import SeatWriteGate
from ra2yr_agent.runtime import handoff
from ra2yr_agent.runtime.instance import INSTANCE_NAME, read_instance as _read_instance
from ra2yr_agent.mcp.monitor import SeatMonitor
from ra2yr_agent.runtime.match_check import check_match
from ra2yr_agent.runtime.prepared import PreparedSnapshot, read_prepared


class MatchError(ValueError):
    """A match or seat could not be registered or resolved."""


def new_key() -> str:
    """A seat key: unguessable, short enough to pass in a message."""
    return secrets.token_urlsafe(24)


def key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@dataclass
class Binding:
    """Who controls one seat, and which key is current.

    The key itself is never stored: only its hash, plus the hashes that already
    bought a claim, so a transfer cannot be undone with the old string.
    """

    key_hash: str = ""
    holder: str | None = None
    acquired_at: str = ""
    revoked: set[str] = field(default_factory=set)

    def to_dict(self) -> dict:
        return {"holder": self.holder,
                "acquired_at": self.acquired_at, "bound": self.holder is not None}


@dataclass
class Seat:
    """One player slot of a match, backed by one prepared directory."""

    name: str
    index: int
    target: Path
    port: int
    manager: GameProcessManager
    engine: object | None = field(default=None, repr=False)
    binding: Binding = field(default_factory=Binding)
    #: Whether a claimed agent started this seat's event receiver.
    stream_started: bool = False
    #: Serializes this seat's Python write flows; closed when the seat retires.
    write_gate: SeatWriteGate = field(default_factory=SeatWriteGate,
                                      repr=False)

    def to_dict(self) -> dict:
        data = {"seat": self.index, "name": self.name,
                "directory": str(self.target), "port": self.port,
                **self.binding.to_dict()}
        seat_id = getattr(self.manager, "seat_id", None)
        if seat_id:
            data["seat_id"] = seat_id
        return data


@dataclass(frozen=True)
class PreparedChange:
    """What a re-registration noticed about the prepared directories."""

    changed: bool = False
    #: The configuration fingerprint changed; a new match (and keys) is needed.
    configuration: bool = False
    #: Seat names/ports changed and were applied in place.
    seats: bool = False

    def __bool__(self) -> bool:
        return self.changed


@dataclass
class Match:
    """A group of seats that play together."""

    id: str
    seats: list[Seat]
    name: str = ""
    #: Initial plaintext keys, in seat order; a host hands them out.
    keys: list[str] = field(default_factory=list)
    #: Whether any seat of this match was started and not stopped since.
    running: bool = False
    #: Seats whose game instance reported that its scenario ended.
    ended_seats: set[int] = field(default_factory=set, repr=False)
    #: Prepared-directory identity captured at registration time.
    prepared: dict[int, PreparedSnapshot] = field(default_factory=dict, repr=False)

    def to_dict(self) -> dict:
        return {"match": self.id, "name": self.name,
                "seats": [seat.to_dict() for seat in self.seats]}

    def key_of(self, seat: Seat) -> str | None:
        """The plaintext key this seat currently accepts, when one is known."""
        try:
            index = self.seats.index(seat)
        except ValueError:
            return None
        return self.keys[index] if index < len(self.keys) else None

    def set_key(self, seat: Seat, key: str) -> None:
        """Keep the plaintext list in step with the binding a rotation changed."""
        try:
            index = self.seats.index(seat)
        except ValueError:
            return
        while len(self.keys) <= index:
            self.keys.append("")
        self.keys[index] = key


def read_instance(target) -> dict:
    """Read one prepared directory's self-description as a match seat."""
    try:
        return _read_instance(target)
    except GameProcessError as error:
        raise MatchError(str(error)) from error


class MatchRegistry:
    """Every match this server knows, and the connection behind each seat."""

    def __init__(self, *, manager_factory=None, engine_factory=None,
                 monitor_interval_s: float = 1.0) -> None:
        self._matches: dict[str, Match] = {}
        self._audit: list[dict] = []
        #: Sessions that lost a seat through a takeover; used only for error text.
        self._displaced: dict[str, dict] = {}
        self._manager = manager_factory or (lambda target: GameProcessManager(target=target))
        self._engine_factory = engine_factory or self._default_engine
        self._monitor = SeatMonitor(self, interval_s=monitor_interval_s)

    @property
    def monitor(self) -> SeatMonitor:
        return self._monitor

    @staticmethod
    def _default_engine(seat: Seat):
        from ra2yr_agent.engine_port import EnginePort

        return EnginePort(port=seat.port)

    def match_info(self, seat: Seat) -> dict:
        """Read this seat's prepared match metadata; report old preparations."""
        setup = read_instance(seat.target).get("match_info")
        if not isinstance(setup, dict):
            raise MatchError(
                "prepared match information is unavailable; re-prepare the match")
        local = setup.get("local_seat")
        if local is not None and local != seat.index:
            raise MatchError(
                "prepared match information belongs to another seat; re-prepare the match")
        return setup

    # -- registration ------------------------------------------------------

    def create(self, targets, name="", *, match_id=None) -> Match:
        """Register the seats described by these prepared directories."""
        if not targets:
            raise MatchError("a match needs at least one prepared directory")
        prepared = []
        seen_ports = set()
        seen_targets = set()
        for target in targets:
            directory = Path(target)
            if str(directory) in seen_targets:
                raise MatchError(f"{directory} is listed twice")
            seen_targets.add(str(directory))
            for match in self._matches.values():
                if any(seat.target == directory for seat in match.seats):
                    raise MatchError(f"{directory} already belongs to match {match.id}")
            info = read_instance(target)
            try:
                snapshot = read_prepared(target)
            except GameProcessError as error:
                raise MatchError(str(error)) from error
            if snapshot.stale:
                raise MatchError(
                    f"{directory} was modified after preparation: "
                    + ", ".join(snapshot.stale) + "; run prepare --update")
            if info["port"] in seen_ports:
                raise MatchError(f"two seats share service port {info['port']}")
            seen_ports.add(info["port"])
            try:
                previous = handoff.live(directory)
            except GameProcessError as error:
                raise MatchError(str(error)) from error
            prepared.append((directory, info, previous, snapshot))
        live = [item[2] for item in prepared]
        known = {item["match_id"] for item in live if item is not None}
        if match_id is None:
            if all(item is not None for item in live) and len(known) == 1:
                match_id = known.pop()
            else:
                match_id = handoff.new_match_id()
        entries = []
        for directory, info, previous, snapshot in prepared:
            fresh = self._take_key()
            binding = Binding(key_hash=key_hash(fresh))
            manager = self._manager(directory)
            if manager is not None:
                manager.match_id = match_id
                manager.seat_index = info["seat"]
                if previous is not None:
                    manager.seat_id = previous["seat_id"]
            seat = Seat(name=info["name"], index=info["seat"],
                        target=directory, port=info["port"],
                        manager=manager, binding=binding)
            entries.append((seat, fresh, snapshot))
        entries.sort(key=lambda item: item[0].index)
        seats = [seat for seat, _key, _snapshot in entries]
        keys = [key for _seat, key, _snapshot in entries]
        if len({seat.index for seat in seats}) != len(seats):
            raise MatchError("two directories claim the same seat")
        match = Match(id=match_id, seats=seats, name=name, keys=keys,
                      prepared={seat.index: snapshot
                                for seat, _key, snapshot in entries})
        self._matches[match.id] = match
        self._monitor.start()
        return match

    def start(self, match_id) -> dict:
        """Start every seat of one match, all at once.

        Each launch also waits for that seat's service port, so starting them
        one by one makes every later window appear after the previous seat has
        finished booting. The seats are independent, so they launch together and
        each reports its own outcome.
        """
        match = self.get(match_id)
        if not match.seats:
            return {"match": match.id, "state": "empty", "running": False, "seats": []}
        # Starting a game is independent of whether a model has claimed its
        # seat: a broken agent can reconnect later without restarting the match.
        # The event stream starts on connect_seat, not here.
        # The seats were registered earlier; prove the directories still agree
        # before the game would load two different configurations or maps.
        problems = check_match([seat.target for seat in match.seats])
        if problems:
            raise MatchError("prepared seat directories do not describe the same match: "
                             + "; ".join(problems))
        with ThreadPoolExecutor(max_workers=len(match.seats)) as pool:
            outcomes = list(pool.map(self._start_seat, match.seats))
        states = [outcome.get("state", "error") for outcome in outcomes]
        match.running = any(state in ("running", "starting") for state in states)
        aggregate = self._aggregate(states)
        return {"match": match.id, "state": aggregate, "running": match.running,
                "seats": [{"seat": seat.index, "process": outcome}
                          for seat, outcome in zip(match.seats, outcomes)]}

    @staticmethod
    def _aggregate(states):
        if not states:
            return "empty"
        if all(state == "stopped" for state in states):
            return "stopped"
        if all(state == "running" for state in states):
            return "running"
        if all(state in ("running", "starting") for state in states):
            return "starting"
        if any(state in ("error", "failed") for state in states):
            return "partial"
        return "partial"

    def _start_seat(self, seat: Seat) -> dict:
        try:
            return self._monitor.start_seat(seat)
        except Exception as error:  # noqa: BLE001 - report per seat, never abort
            return {"state": "error", "message": f"{type(error).__name__}: {error}"}

    def stop(self, match_id, *, force=False) -> dict:
        """Stop every running seat of one match, all at once.

        The seats must be asked to quit *concurrently*: the game services a
        close request in its own loop, and the first seat to exit ends the
        match. Any seat still running then sits on the score screen, where the
        close event is never handled again and only a kill works.
        """
        match = self.get(match_id)
        if not match.seats:
            return {"match": match.id, "seats": []}
        with ThreadPoolExecutor(max_workers=len(match.seats)) as pool:
            outcomes = list(pool.map(
                lambda seat: self._stop_seat(seat, force=force), match.seats))
        # Any status other than confirmed stopped is uncertain: the lease
        # follows reality, not the intent to stop.
        match.running = any(outcome.get("state") != "stopped" for outcome in outcomes)
        if not match.running:
            self.retire(match)
        return {"match": match.id,
                "seats": [{"seat": seat.index, **outcome}
                          for seat, outcome in zip(match.seats, outcomes)]}

    def _inspect(self, match: Match) -> dict:
        """Report the configured game processes, not seat bindings."""
        seats = []
        states = []
        for seat in match.seats:
            process = {key: value for key, value in self._monitor.status(seat).items()
                       if key not in ("since", "checked_at")}
            states.append(process.get("state", "error"))
            seats.append({"seat": seat.index, "process": process, **seat.to_dict()})
        return {"match": match.id, "name": match.name,
                "state": self._aggregate(states),
                "running": any(state in ("running", "starting") for state in states),
                "seats": seats}

    def _stop_seat(self, seat: Seat, *, force: bool) -> dict:
        try:
            return self._monitor.stop_seat(seat, force=force)
        except Exception as error:  # noqa: BLE001 - report per seat, never abort
            return {"state": "error", "message": f"{type(error).__name__}: {error}"}

    def mark_ended(self, seat: Seat) -> bool:
        """Retire after every seat reports end and all instance processes stop."""
        for match in list(self._matches.values()):
            if seat not in match.seats:
                continue
            match.ended_seats.add(seat.index)
            if len(match.ended_seats) < len(match.seats):
                return False
            if self.has_running_instances(match):
                return False
            self.retire(match)
            return True
        return False

    def has_running_instances(self, match: Match) -> bool:
        """Check every process before releasing directories for another match."""
        active = False
        uncertain = False
        for seat in match.seats:
            try:
                # Decide from the manager's current view: a stale cache must
                # never release a directory that still has a live process.
                status = self._monitor.refresh(seat)
            except Exception:  # noqa: BLE001 - unknown state must not release a live match
                uncertain = True
                continue
            if status.get("game") is not None or status.get("state") != "stopped":
                active = True
        match.running = active or uncertain
        return match.running

    def current(self, directories) -> Match | None:
        """The match already registered for exactly these directories, in order."""
        wanted = [str(Path(item)) for item in directories]
        for match in self._matches.values():
            if [str(seat.target) for seat in match.seats] == wanted:
                return match
        return None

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

    def _fresh_key(self) -> str:
        """A key whose hash appears nowhere in this registry, past or present."""
        while True:
            candidate = new_key()
            digest = key_hash(candidate)
            if not any(digest == seat.binding.key_hash or digest in seat.binding.revoked
                       for seat in self.seats()):
                return candidate

    # -- displaced sessions -------------------------------------------------

    def displaced(self, client) -> dict | None:
        """Why this session lost its last seat, or None when it never had one."""
        if not isinstance(client, str) or not client:
            return None
        return self._displaced.get(client)

    def _displace(self, client, seat: Seat, reason: str) -> None:
        if not isinstance(client, str) or not client:
            return
        self._displaced[client] = {
            "match_id": self.match_of(seat),
            "seat_id": getattr(seat.manager, "seat_id", None),
            "seat_index": seat.index,
            "seat_name": seat.name,
            "reason": reason,
        }

    def seat_by_key(self, key) -> Seat | None:
        if not isinstance(key, str) or not key:
            return None
        digest = key_hash(key)
        return next((seat for seat in self.seats() if seat.binding.key_hash == digest), None)

    def seat_of(self, client) -> Seat | None:
        if not isinstance(client, str) or not client:
            return None
        return next((seat for seat in self.seats() if seat.binding.holder == client), None)

    def claim(self, key, client) -> tuple[Seat, str, str | None]:
        """Bind ``client`` to the seat this key opens, replacing any previous holder.

        The key that bought the claim is retired and a new one is returned, so a
        displaced session cannot take the seat back with the string it still has.
        The third result names a displaced session only when the holder changes.
        """
        if not isinstance(client, str) or not client:
            raise MatchError("claiming a seat needs a caller identity")
        seat = self.seat_by_key(key)
        if seat is None:
            raise MatchError("unknown seat key")
        previous = seat.binding.holder
        for other in self.seats():
            if other is not seat and other.binding.holder == client:
                other.binding.holder = None
                self._record(other, "release", client)
        if previous is not None and previous != client:
            self._displace(previous, seat, "seat_taken_over")
        self._displaced.pop(client, None)
        seat.binding.revoked.add(seat.binding.key_hash)
        fresh = self._take_key()
        seat.binding.key_hash = key_hash(fresh)
        seat.binding.holder = client
        seat.binding.acquired_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._match_of(seat).set_key(seat, fresh)
        self._record(seat, "claim", client)
        return seat, fresh, previous if previous != client else None

    def _match_of(self, seat: Seat) -> Match:
        for match in self._matches.values():
            if seat in match.seats:
                return match
        raise MatchError("seat does not belong to any match")

    def retire(self, match: Match) -> None:
        """Forget a match: its keys stop opening anything and its engines close."""
        removed = self._matches.pop(match.id, None)
        if removed is None:
            return
        for seat in removed.seats:
            self._monitor.forget(seat)
            engine, seat.engine = seat.engine, None
            close = getattr(engine, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001 - a dead connection must not block
                    pass
            seat.binding.key_hash = ""
            seat.binding.revoked.clear()
            seat.binding.holder = None
            seat.binding.acquired_at = ""
            close_gate = getattr(seat.write_gate, "close", None)
            if callable(close_gate):
                close_gate()
        removed.keys.clear()
        removed.ended_seats.clear()
        removed.running = False
        for client, record in list(self._displaced.items()):
            if record.get("match_id") == removed.id:
                self._displaced.pop(client, None)

    def reconcile(self, match: Match, *, apply: bool = True) -> PreparedChange:
        """Compare registered seats with their directories after a re-prepare.

        Configuration changes are reported but never applied: the caller must
        retire the match and create a new one so keys are rotated. Seat
        name/port changes are applied in place by closing the stale connection.
        A generated file that no longer matches the manifest is refused; that
        usually means a prepare run failed halfway.
        """
        seats = False
        engine = False
        replacements: dict[int, PreparedSnapshot] = {}
        for seat in match.seats:
            try:
                snapshot = read_prepared(seat.target)
            except GameProcessError as error:
                raise MatchError(str(error)) from error
            if snapshot.stale:
                raise MatchError(
                    f"{seat.target} was modified after preparation: "
                    + ", ".join(snapshot.stale) + "; run prepare --update")
            old = match.prepared.get(seat.index)
            if old is None:
                replacements[seat.index] = snapshot
                continue
            if old.fingerprint is not None and snapshot.fingerprint is not None:
                configuration = old.fingerprint != snapshot.fingerprint
            else:
                configuration = old.configuration_changed(snapshot)
            if configuration:
                return PreparedChange(changed=True, configuration=True)
            if (old.seat != snapshot.seat or old.udp_port != snapshot.udp_port
                    or old.player_count != snapshot.player_count
                    or old.seats != snapshot.seats):
                return PreparedChange(changed=True, configuration=True)
            if old.name != snapshot.name or old.port != snapshot.port:
                if apply:
                    seat.name = snapshot.name
                    seat.port = snapshot.port
                    engine, seat.engine = seat.engine, None
                    close = getattr(engine, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:  # noqa: BLE001 - a dead connection must not block
                            pass
                seats = True
                replacements[seat.index] = snapshot
                continue
            if old.generated_files_changed(snapshot):
                raise MatchError(
                    f"{seat.target} generated files changed without a new configuration; "
                    "run prepare --update")
            if old.engine_files_changed(snapshot):
                engine = True
            replacements[seat.index] = snapshot
        if apply and replacements:
            match.prepared.update(replacements)
        return PreparedChange(changed=seats or engine, seats=seats)

    def refresh(self, match: Match) -> bool:
        """Backward-compatible boolean wrapper around :meth:`reconcile`."""
        return self.reconcile(match).changed

    def _take_key(self) -> str:
        """One fresh key that no seat in this registry has ever had."""
        return self._fresh_key()

    def _record(self, seat: Seat, action: str, client) -> None:
        self._audit.append({"seat": seat.index, "match": self.match_of(seat),
                            "action": action, "client": client,
                            "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    def match_of(self, seat: Seat) -> str:
        for match in self._matches.values():
            if seat in match.seats:
                return match.id
        return ""

    def audit(self) -> list[dict]:
        return list(self._audit)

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
        return {"matches": [self._inspect(match) for match in matches]}

    def list_status(self) -> list[dict]:
        return [self._inspect(match) for match in self.matches()]

    def close(self) -> None:
        self._monitor.close()
        for match in list(self._matches.values()):
            self.retire(match)
