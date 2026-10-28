"""Shutdown behaviour of the stdio entry point."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from ra2yr_agent.mcp import server as server_module


class MainTest(unittest.TestCase):
    def _run_with(self, error: BaseException) -> None:
        class Failing:
            def run(self, *_args, **_kwargs):
                raise error

        with patch.object(server_module, "MCPServer", Failing):
            server_module.main()

    def test_keyboard_interrupt_is_a_clean_exit(self):
        self._run_with(KeyboardInterrupt())

    def test_broken_pipe_is_a_clean_exit(self):
        self._run_with(BrokenPipeError())


if __name__ == "__main__":
    unittest.main()


class ConfigBindingTest(unittest.TestCase):
    """One config file names the instance; its ra2yrcpp.json names the port."""

    def test_server_for_config_uses_the_recorded_service_port(self):
        import json
        import tempfile
        from pathlib import Path

        created = {}

        class Recorder:
            def __init__(self, **kwargs):
                created.update(kwargs)

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "ra2yrcpp.json").write_text(json.dumps({"port": 14522}))
            config = Path(root) / "config.json"
            config.write_text(json.dumps({"target_dir": str(target)}))

            with patch.object(server_module, "MCPServer", Recorder), \
                    patch("ra2yr_agent.runtime.load_config",
                          return_value={"target_dir": str(target)}), \
                    patch("ra2yr_agent.runtime.target_directory",
                          return_value=(target, {})), \
                    patch("ra2yr_agent.engine_port.EnginePort",
                          side_effect=lambda **kwargs: created.update(engine=kwargs) or object()), \
                    patch("ra2yr_agent.runtime.GameProcessManager", return_value=object()):
                server_module.server_for_config(config)

        self.assertEqual(created.get("engine"), {"port": 14522})


class RegistryBindingTest(unittest.TestCase):
    """A prepared directory that describes itself becomes a one-seat match."""

    def test_server_for_config_registers_the_instance(self):
        import json
        import tempfile
        from pathlib import Path

        registered = {}

        class FakeRegistry:
            def __init__(self):
                registered["registry"] = self
                self.created = []

            def create(self, targets):
                self.created.append(list(targets))
                return object()

        class Recorder:
            def __init__(self, **kwargs):
                registered.update(kwargs)

        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "target"
            target.mkdir()
            (target / "game-runtime-manifest.json").write_text(json.dumps({"files": []}))
            (target / "gamemd-spawn-ra2yrcpp.exe").write_bytes(b"launcher")
            (target / "instance.json").write_text(json.dumps({"schema": 1, "seat": 0, "port": 1}))
            config = Path(root) / "config.json"
            config.write_text(json.dumps({"target_dir": str(target)}))

            with patch.object(server_module, "MCPServer", Recorder), \
                    patch("ra2yr_agent.runtime.load_config",
                          return_value={"target_dir": str(target)}), \
                    patch("ra2yr_agent.mcp.matches.MatchRegistry", FakeRegistry):
                server_module.server_for_config(config)

        registry = registered["registry"]
        self.assertEqual(registry.created, [[target]])
        self.assertIs(registered["registry"], registry)

    def test_several_seats_require_a_binding(self):
        class Registry:
            @staticmethod
            def seats():
                return [object(), object()]

        from ra2yr_agent.runtime import GameProcessError
        server = server_module.MCPServer(registry=Registry())
        with self.assertRaisesRegex(GameProcessError, "seats are registered"):
            server._port()
