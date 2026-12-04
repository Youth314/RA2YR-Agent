"""Lifecycle of the one game instance prepared for this checkout.

A ``game_id`` is the public handle for a process. It is bound internally to the
PID, the process creation time and the launcher path so that a recycled PID is
never treated as the same game.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import replace
from pathlib import Path
from threading import Lock, RLock

from ra2yr_agent.observability import record
from ra2yr_agent.runtime import affinity, handoff
from ra2yr_agent.runtime import process

#: The game bridge listens on loopback; WSL reaches it through localhost.
LOCALHOST = "127.0.0.1"
from ra2yr_agent.runtime.instance import (
    GameInstance,
    GameProcessError,
    GameProcessState,
    default_config_path,
    load_config,
    match_instances,
    read_instance,
    target_directory,
)


def new_game_id() -> str:
    return "game-" + uuid.uuid4().hex


#: How long a terminated process may take to disappear.
TERMINATE_GRACE = 10.0


class GameProcessManager:
    """Lifecycle of one prepared directory, named by a config or by the directory.

    A registry that already knows the directory (an instance created from a
    match description) does not need a config file, so both entry points share
    the same discovery and identity rules.
    """

    def __init__(self, config_path=None, *, target=None) -> None:
        if target is not None:
            if config_path is not None:
                raise ValueError("pass either a config path or a target directory")
            self._config_path = None
            self._target = Path(target)
        else:
            self._config_path = (Path(config_path) if config_path is not None
                                 else default_config_path())
            self._target = None
        self._instances: dict[str, GameInstance] = {}
        # Event-driven status checks may race explicit stop calls.
        self._instances_lock = RLock()
        # handoff is read-modify-written from both the request and event threads.
        self._handoff_lock = Lock()
        # Match context, supplied by the registry; standalone use leaves them empty.
        self.match_id: str | None = None
        self.seat_index: int | None = None
        self.seat_id: str | None = None

    # -- discovery ---------------------------------------------------------

    def _settings(self):
        if self._target is not None:
            target, executable = target_directory({"target_dir": str(self._target)})
        else:
            config = load_config(self._config_path)
            target, executable = target_directory(config)
        return target, executable, process.service_port(target)

    def _discover(self, executable):
        found = process.instance_processes(executable)
        if len(found) > 1:
            raise GameProcessError(
                f"{len(found)} game processes are running from {Path(executable).parent}; "
                "expected at most one")
        return found[0] if found else None

    def _adopt(self, found, target, executable, port, *, engine_ready=None):
        pid, created_at = found
        ready = process.probe_port(port) if engine_ready is None else engine_ready
        with self._instances_lock:
            known = next(
                (item for item in self._instances.values()
                 if item.pid == pid and item.created_at == created_at), None)
            if known is not None:
                updated = replace(known, engine_ready=ready, state=GameProcessState.RUNNING)
            else:
                updated = GameInstance(
                    game_id=new_game_id(), pid=pid, created_at=created_at,
                    executable=str(executable), directory=str(target), port=port,
                    engine_ready=ready, state=GameProcessState.RUNNING)
            self._instances[updated.game_id] = updated
        self._write_handoff(target, pid=pid, start_time=created_at, port=port,
                            status="ready" if ready else "starting")
        return updated

    def _write_handoff(self, target, *, pid, start_time, port, status) -> None:
        """Keep one record per process instance and reuse it after an MCP restart."""
        with self._handoff_lock:
            try:
                existing = handoff.read(target)
            except GameProcessError:
                existing = None
            same = (existing is not None and existing["pid"] == pid
                    and (not existing["start_time"] or not start_time
                         or existing["start_time"] == start_time))
            match_id = self.match_id or (existing["match_id"] if same else None)
            if match_id is None:
                match_id = handoff.new_match_id()
            seat_id = existing["seat_id"] if same else handoff.new_seat_id()
            record = {
                "schema": handoff.SCHEMA,
                "match_id": match_id,
                "seat_id": seat_id,
                "seat_index": self.seat_index if self.seat_index is not None else 0,
                "pid": pid,
                "start_time": start_time or "",
                "port": port,
                "host": LOCALHOST,
                "status": status,
            }
            if existing == record:
                self.match_id, self.seat_id = match_id, seat_id
                return
            handoff.write(target, record)
            self.match_id, self.seat_id = match_id, seat_id

    def _forget_executable(self, executable):
        with self._instances_lock:
            game_ids = [key for key, item in self._instances.items()
                        if item.executable == str(executable)]
            for game_id in game_ids:
                self._instances.pop(game_id, None)

    def _await_process(self, executable):
        deadline = process.time.monotonic() + process.STARTUP_GRACE
        while True:
            found = self._discover(executable)
            if found is not None:
                return found
            if process.time.monotonic() >= deadline:
                raise GameProcessError(
                    f"the launcher did not start from {Path(executable).parent}")
            process.time.sleep(process.POLL_INTERVAL)

    # -- affinity ----------------------------------------------------------

    def _seat(self):
        """Seat index this directory plays, or ``None`` when it cannot be read."""
        if self._target is not None:
            try:
                return read_instance(self._target)["seat"]
            except GameProcessError:
                return None
        return match_instances(load_config(self._config_path))[0]["seat"]

    def _affinity_settings(self):
        if self._target is not None:
            return affinity.settings({})
        return affinity.settings(load_config(self._config_path))

    def _affinity_target(self):
        """The core this seat should use, or a report explaining why there is none."""
        settings = self._affinity_settings()
        if not settings["enabled"]:
            return {"enabled": False}
        seat = self._seat()
        if seat is None:
            return {"enabled": True, "seat": None, "cpu": None, "mask": None,
                    "verified": False,
                    "error": "no seat in instance.json; the affinity was not applied"}
        if settings["cores"] is not None:
            topology = logical = None
        else:
            topology = process.cpu_topology()
            logical = None if topology else process.logical_cpu_count()
        cpu, mask, note = affinity.allocation(seat, settings, topology=topology,
                                              logical=logical)
        target = {"enabled": True, "seat": seat, "cpu": cpu, "mask": mask}
        if note:
            target["note"] = note
        return target

    @staticmethod
    def _record_affinity(target):
        if not target.get("enabled"):
            return
        if target.get("error"):
            result = "failed"
        elif target.get("verified"):
            result = "verified"
        else:
            result = "set"
        record("game.affinity", result=result,
               cpu=target.get("cpu"), mask=target.get("mask"))

    def _pin(self, pid):
        """Pin the seat's core on one process; a failure is reported, not raised."""
        target = self._affinity_target()
        if not target["enabled"] or target.get("cpu") is None:
            self._record_affinity(target)
            return target
        try:
            readback = process.apply_affinity(pid, target["mask"])
            target.update(applied=True, verified=readback == target["mask"])
            if target["verified"]:
                target.pop("readback", None)
            else:
                target["readback"] = readback
        except Exception as error:  # noqa: BLE001 - the game keeps running
            target.update(applied=False, verified=False,
                          error=f"{type(error).__name__}: {error}")
        self._record_affinity(target)
        return target

    def _confirm(self, pid, target):
        """Read the mask back after startup and put it back if something reset it.

        The display wrapper no longer writes affinity (its vendored build drops
        that call), so the only remaining writer is the spawner's early CPU 0
        assignment; one confirmation after the service starts covers it.
        """
        if not target.get("applied") or target.get("cpu") is None:
            return target
        try:
            readback = process.read_affinity(pid)
            if readback != target["mask"]:
                target["reapplied"] = True
                readback = process.apply_affinity(pid, target["mask"])
            target["verified"] = readback == target["mask"]
            if target["verified"]:
                target.pop("readback", None)
            else:
                target["readback"] = readback
        except Exception as error:  # noqa: BLE001 - the game keeps running
            target.update(verified=False, error=f"{type(error).__name__}: {error}")
        self._record_affinity(target)
        return target

    # -- operations --------------------------------------------------------

    def start(self) -> dict:
        """Start the prepared instance, or report the one already running."""
        target, executable, port = self._settings()
        found = self._discover(executable)
        launched = found is None
        if launched:
            process.launch(executable, target)
            found = self._await_process(executable)
        instance = self._adopt(found, target, executable, port, engine_ready=False)
        assigned = self._pin(instance.pid)
        if not instance.engine_ready:
            ready = process.wait_for_service(port)
            instance = replace(instance, engine_ready=ready)
            with self._instances_lock:
                self._instances[instance.game_id] = instance
            self._write_handoff(target, pid=instance.pid, start_time=instance.created_at,
                                port=port, status="ready" if ready else "starting")
            if launched:
                # The spawner hooks the game's own LoadSettings, which writes
                # CPU 0 during startup, possibly after the service is already
                # listening. The main window exists only after that hook, so
                # confirm the mask once the window is up.
                process.wait_for_window(instance.pid)
            assigned = self._confirm(instance.pid, assigned)
        return {"state": str(instance.state), "game": instance.to_dict(),
                "affinity": assigned}

    def status(self, game_id=None) -> dict:
        """Report the prepared instance; ``engine_ready`` is not "in a match"."""
        target, executable, port = self._settings()
        found = self._discover(executable)
        if found is None:
            self._forget_executable(executable)
            if game_id is None:
                return {"state": str(GameProcessState.STOPPED), "game": None,
                        "directory": str(target), "port": port}
            raise GameProcessError(f"unknown game_id {game_id}; no game is running")
        instance = self._adopt(found, target, executable, port)
        if game_id is not None and game_id != instance.game_id:
            raise GameProcessError(
                f"unknown game_id {game_id}; the running game is {instance.game_id}")
        return {"state": str(instance.state), "game": instance.to_dict(),
                "directory": str(target), "port": port}

    def stop(self, game_id, *, force=False) -> dict:
        """Close the instance, terminating it once a polite close stops working.

        The game window disappearing does not end the process, so waiting on the
        window alone never finishes. ``force`` skips the polite attempt.
        """
        if not isinstance(game_id, str) or not game_id:
            raise GameProcessError("game_id is required")
        _, executable, _ = self._settings()
        with self._instances_lock:
            instance = self._instances.get(game_id)
        if instance is None:
            raise GameProcessError(f"unknown game_id {game_id}")
        running = [(pid, created) for pid, created in process.instance_processes(executable)
                   if pid == instance.pid]
        if not running:
            with self._instances_lock:
                self._instances.pop(game_id, None)
            return {"game_id": game_id, "state": str(GameProcessState.STOPPED),
                    "stopped": True, "forced": False}
        _, created_at = running[0]
        if instance.created_at and created_at and created_at != instance.created_at:
            raise GameProcessError(
                f"process {instance.pid} is a different process now; refusing to stop it")
        forced = bool(force)
        if force:
            process.terminate(instance.pid)
        else:
            # SC_CLOSE is an in-game event: the game loop services it a few
            # seconds later, so a short wait always falls through. WM_CLOSE is
            # NOT a fallback — it only destroys the window, leaving a process
            # that still holds the service port and can no longer be asked to
            # quit. A Windows-side failure here still ends in a termination
            # rather than an opaque tool error.
            try:
                process.request_quit(instance.pid)
                exited = process.wait_for_exit(instance.pid, timeout=process.STOP_GRACE)
            except Exception as error:  # noqa: BLE001 - a wait failure must fall back
                logging.getLogger(__name__).warning(
                    "polite close of %s failed: %s", instance.pid, error)
                exited = False
            if not exited:
                process.terminate(instance.pid)
                forced = True
        if process.wait_for_exit(instance.pid, timeout=TERMINATE_GRACE):
            with self._instances_lock:
                self._instances.pop(game_id, None)
            try:
                handoff.mark_stopped(self._settings()[0], pid=instance.pid,
                                     start_time=instance.created_at)
            except Exception:  # noqa: BLE001 - a stale record must not block stopping
                logging.getLogger(__name__).warning(
                    "could not mark handoff stopped for %s", instance.pid)
            return {"game_id": game_id, "state": str(GameProcessState.STOPPED),
                    "stopped": True, "forced": forced}
        return {"game_id": game_id, "state": str(GameProcessState.RUNNING),
                "stopped": False, "forced": forced,
                "message": "the process survived termination; inspect it before starting again"}

    def focus(self, game_id) -> dict:
        with self._instances_lock:
            instance = self._instances.get(game_id)
        if instance is None:
            raise GameProcessError(f"unknown game_id {game_id}")
        process.focus_window(instance.pid)
        return {"state": str(instance.state), "game": instance.to_dict()}
