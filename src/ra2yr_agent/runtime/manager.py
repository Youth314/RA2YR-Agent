"""Lifecycle of the one game instance prepared for this checkout.

A ``game_id`` is the public handle for a process. It is bound internally to the
PID, the process creation time and the launcher path so that a recycled PID is
never treated as the same game.
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from pathlib import Path

from ra2yr_agent.runtime import process
from ra2yr_agent.runtime.instance import (
    GameInstance,
    GameProcessError,
    GameProcessState,
    default_config_path,
    load_config,
    target_directory,
)


def new_game_id() -> str:
    return "game-" + uuid.uuid4().hex


class GameProcessManager:
    def __init__(self, config_path=None) -> None:
        self._config_path = Path(config_path) if config_path is not None else default_config_path()
        self._instances: dict[str, GameInstance] = {}

    # -- discovery ---------------------------------------------------------

    def _settings(self):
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
        known = next(
            (item for item in self._instances.values()
             if item.pid == pid and item.created_at == created_at), None)
        ready = process.probe_port(port) if engine_ready is None else engine_ready
        if known is not None:
            updated = replace(known, engine_ready=ready, state=GameProcessState.RUNNING)
        else:
            updated = GameInstance(
                game_id=new_game_id(), pid=pid, created_at=created_at,
                executable=str(executable), directory=str(target), port=port,
                engine_ready=ready, state=GameProcessState.RUNNING)
        self._instances[updated.game_id] = updated
        return updated

    def _forget_executable(self, executable):
        for game_id in [key for key, item in self._instances.items()
                        if item.executable == str(executable)]:
            del self._instances[game_id]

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

    # -- operations --------------------------------------------------------

    def start(self) -> dict:
        """Start the prepared instance, or report the one already running."""
        target, executable, port = self._settings()
        found = self._discover(executable)
        if found is None:
            process.launch(executable, target)
            found = self._await_process(executable)
        instance = self._adopt(found, target, executable, port, engine_ready=False)
        if not instance.engine_ready:
            ready = process.wait_for_service(port)
            instance = replace(instance, engine_ready=ready)
            self._instances[instance.game_id] = instance
        return {"state": str(instance.state), "game": instance.to_dict()}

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
        """Close the instance; ``force`` terminates it instead of asking politely."""
        if not isinstance(game_id, str) or not game_id:
            raise GameProcessError("game_id is required")
        _, executable, _ = self._settings()
        instance = self._instances.get(game_id)
        if instance is None:
            raise GameProcessError(f"unknown game_id {game_id}")
        running = [(pid, created) for pid, created in process.instance_processes(executable)
                   if pid == instance.pid]
        if not running:
            del self._instances[game_id]
            return {"game_id": game_id, "state": str(GameProcessState.STOPPED),
                    "stopped": True, "forced": False}
        _, created_at = running[0]
        if instance.created_at and created_at and created_at != instance.created_at:
            raise GameProcessError(
                f"process {instance.pid} is a different process now; refusing to stop it")
        if force:
            process.terminate(instance.pid)
        else:
            process.request_close(instance.pid)
        if process.wait_until_gone(executable):
            del self._instances[game_id]
            return {"game_id": game_id, "state": str(GameProcessState.STOPPED),
                    "stopped": True, "forced": bool(force)}
        return {"game_id": game_id, "state": str(GameProcessState.RUNNING),
                "stopped": False, "forced": bool(force),
                "message": "still running; pass force=true to terminate it"}

    def focus(self, game_id) -> dict:
        instance = self._instances.get(game_id)
        if instance is None:
            raise GameProcessError(f"unknown game_id {game_id}")
        process.focus_window(instance.pid)
        return {"state": str(instance.state), "game": instance.to_dict()}
